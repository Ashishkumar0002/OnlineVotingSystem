# ========================================
# AUTHENTICATION ROUTES
# ========================================
# This file contains all authentication-related routes
# Handles login, logout, and registration

from flask import Blueprint, render_template, request, redirect, url_for, session, flash, abort, send_from_directory
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.exceptions import RequestEntityTooLarge
from datetime import datetime
from models import db
from models.user import User
from models.voter import Voter
from models.candidate import Candidate
from utils.helpers import validate_password, validate_email, validate_aadhaar, validate_phone_number, generate_voter_id
import posixpath
from flask import current_app
from utils.eligibility import parse_policy
from utils.profile_images import save_profile_image, discard_new_image, is_private_image, image_directory

# Create a blueprint for auth routes
# A blueprint is like a mini Flask app with its own routes
auth_bp = Blueprint('auth', __name__)

# ===== LOGIN ROUTE =====
@auth_bp.route('/login', methods=['GET', 'POST'])
def login():
    """
    Handle user login
    Users enter email and password to access their dashboard
    """
    if request.method == 'POST':
        # Get email and password from the form
        email = request.form.get('email', '').strip()
        password = request.form.get('password', '').strip()
        role = request.form.get('role', 'voter')  # Which role is logging in
        
        # Validate inputs
        if not email or not password:
            flash('Email and password are required', 'error')
            return redirect(url_for('auth.login'))
        
        # Find user in database
        user = User.query.filter_by(email=email, role=role).first()
        
        # Check if user exists and password is correct
        if user and check_password_hash(user.password, password):
            # Password is correct - log the user in
            session['user_id'] = user.id
            session['role'] = user.role
            flash(f'Welcome {user.name}!', 'success')
            
            # Redirect to appropriate dashboard based on role
            if user.role == 'admin':
                return redirect(url_for('admin.dashboard'))
            elif user.role == 'voter':
                return redirect(url_for('voter.dashboard'))
            elif user.role == 'candidate':
                return redirect(url_for('candidate.dashboard'))
        else:
            # Login failed - wrong email or password
            flash('Invalid email, password, or role', 'error')
            return redirect(url_for('auth.login'))
    
    # Show login form (GET request)
    return render_template('auth/login.html')

# ===== LOGOUT ROUTE =====
@auth_bp.route('/logout')
def logout():
    """
    Handle user logout
    Clear the session to log the user out
    """
    # Remove user from session
    session.clear()
    flash('You have been logged out', 'success')
    return redirect(url_for('main.index'))

# ===== VOTER REGISTRATION ROUTE =====
@auth_bp.route('/register-voter', methods=['GET', 'POST'])
def register_voter():
    """
    Handle voter registration
    Voters fill in their details and submit for admin approval
    """
    if request.method == 'POST':
        uploaded_image = None
        try:
            # Get form data
            name = request.form.get('name', '').strip()
            email = request.form.get('email', '').strip()
            password = request.form.get('password', '').strip()
            password_confirm = request.form.get('password_confirm', '').strip()
            date_of_birth = request.form.get('date_of_birth', '').strip()
            father_name = request.form.get('father_name', '').strip()
            phone_number = request.form.get('phone_number', '').strip()
            aadhaar_number = request.form.get('aadhaar_number', '').strip()
            occupation = request.form.get('occupation', '').strip()
            
            # Validate all required fields
            if not all([name, email, password, date_of_birth, father_name, 
                       phone_number, aadhaar_number, occupation]):
                flash('All fields are required', 'error')
                return redirect(url_for('auth.register_voter'))
            
            # Reject invalid or future birth dates before creating any records.
            try:
                birth_date = datetime.strptime(date_of_birth, '%Y-%m-%d').date()
            except ValueError:
                flash('Enter a valid date of birth.', 'error')
                return redirect(url_for('auth.register_voter'))
            if birth_date > datetime.now().date():
                flash('Date of birth cannot be in the future.', 'error')
                return redirect(url_for('auth.register_voter'))

            # The approved demo rule uses the election start date, not today's age.
            policy = parse_policy(current_app.config.get('ELECTION_START_DATE'))
            if not policy:
                flash('Voter registration is unavailable until the election start date is configured.', 'error')
                return redirect(url_for('auth.register_voter'))
            if not policy.permits(birth_date):
                flash('Voters must be at least 18 on the election start date.', 'error')
                return redirect(url_for('auth.register_voter'))

            # Validate email format
            if not validate_email(email):
                flash('Invalid email format', 'error')
                return redirect(url_for('auth.register_voter'))
            
            # Check if email already exists
            if User.query.filter_by(email=email).first():
                flash('Email already registered', 'error')
                return redirect(url_for('auth.register_voter'))
            
            # Validate password match
            if password != password_confirm:
                flash('Passwords do not match', 'error')
                return redirect(url_for('auth.register_voter'))
            
            # Validate password strength
            is_valid, message = validate_password(password)
            if not is_valid:
                flash(message, 'error')
                return redirect(url_for('auth.register_voter'))
            
            # Validate Aadhaar format
            if not validate_aadhaar(aadhaar_number):
                flash('Aadhaar must be 12 digits', 'error')
                return redirect(url_for('auth.register_voter'))
            
            # Check if Aadhaar already registered
            if Voter.query.filter_by(aadhaar_number=aadhaar_number).first():
                flash('Aadhaar number already registered', 'error')
                return redirect(url_for('auth.register_voter'))
            
            # Validate phone number
            if not validate_phone_number(phone_number):
                flash('Phone number must be 10 digits', 'error')
                return redirect(url_for('auth.register_voter'))
            
            # Handle only verified raster images; storage is outside static/.
            profile_image = 'default.jpg'
            file = request.files.get('profile_image')
            if file and file.filename:
                profile_image = save_profile_image(file)
                uploaded_image = profile_image
            
            # Create new user
            new_user = User(
                email=email,
                name=name,
                role='voter',
                password=generate_password_hash(password),
                profile_image=profile_image,
                is_verified=False,
                created_at=datetime.now()
            )
            
            db.session.add(new_user)
            db.session.flush()  # Get the user ID without committing
            
            # Create voter record
            new_voter = Voter(
                user_id=new_user.id,
                date_of_birth=birth_date,
                father_name=father_name,
                phone_number=phone_number,
                aadhaar_number=aadhaar_number,
                occupation=occupation,
                status='pending',
                is_approved=False
            )
            
            db.session.add(new_voter)
            db.session.commit()
            uploaded_image = None  # Save succeeded; do not clean up this file.
            
            flash('Registration successful! Please wait for admin approval.', 'success')
            return redirect(url_for('auth.login'))
            
        except RequestEntityTooLarge:
            db.session.rollback()
            discard_new_image(uploaded_image)
            raise
        except ValueError as e:
            db.session.rollback()
            discard_new_image(uploaded_image)
            flash(str(e), 'error')
            return redirect(url_for('auth.register_voter'))
        except Exception:
            db.session.rollback()
            discard_new_image(uploaded_image)
            current_app.logger.warning('Registration transaction failed.')
            flash('Registration failed. Please try again.', 'error')
            return redirect(url_for('auth.register_voter'))
    
    # Show voter registration form (GET request)
    return render_template('auth/register_voter.html')

# ===== CANDIDATE REGISTRATION ROUTE =====
@auth_bp.route('/register-candidate', methods=['GET', 'POST'])
def register_candidate():
    """
    Handle candidate registration
    Candidates register to contest in the election
    """
    if request.method == 'POST':
        uploaded_image = None
        try:
            # Get form data
            name = request.form.get('name', '').strip()
            email = request.form.get('email', '').strip()
            password = request.form.get('password', '').strip()
            password_confirm = request.form.get('password_confirm', '').strip()
            party_name = request.form.get('party_name', '').strip()
            
            # Validate all required fields
            if not all([name, email, password, party_name]):
                flash('All fields are required', 'error')
                return redirect(url_for('auth.register_candidate'))
            
            # Validate email format
            if not validate_email(email):
                flash('Invalid email format', 'error')
                return redirect(url_for('auth.register_candidate'))
            
            # Check if email already exists
            if User.query.filter_by(email=email).first():
                flash('Email already registered', 'error')
                return redirect(url_for('auth.register_candidate'))
            
            # Validate password match
            if password != password_confirm:
                flash('Passwords do not match', 'error')
                return redirect(url_for('auth.register_candidate'))
            
            # Validate password strength
            is_valid, message = validate_password(password)
            if not is_valid:
                flash(message, 'error')
                return redirect(url_for('auth.register_candidate'))
            
            # Do not collect unused candidate DOB, phone or Aadhaar fields.
            # Handle only verified raster images; storage is outside static/.
            profile_image = 'default.jpg'
            file = request.files.get('profile_image')
            if file and file.filename:
                profile_image = save_profile_image(file)
                uploaded_image = profile_image
            
            # Create new user
            new_user = User(
                email=email,
                name=name,
                role='candidate',
                password=generate_password_hash(password),
                profile_image=profile_image,
                is_verified=False,
                created_at=datetime.now()
            )
            
            db.session.add(new_user)
            db.session.flush()
            
            # Create candidate record
            new_candidate = Candidate(
                user_id=new_user.id,
                party_name=party_name,
                nomination_status='pending',
                is_approved=False
            )
            
            db.session.add(new_candidate)
            db.session.commit()
            uploaded_image = None  # Save succeeded; do not clean up this file.
            
            flash('Candidate registration submitted! Wait for admin approval.', 'success')
            return redirect(url_for('auth.login'))
            
        except RequestEntityTooLarge:
            db.session.rollback()
            discard_new_image(uploaded_image)
            raise
        except ValueError as e:
            db.session.rollback()
            discard_new_image(uploaded_image)
            flash(str(e), 'error')
            return redirect(url_for('auth.register_candidate'))
        except Exception:
            db.session.rollback()
            discard_new_image(uploaded_image)
            current_app.logger.warning('Registration transaction failed.')
            flash('Registration failed. Please try again.', 'error')
            return redirect(url_for('auth.register_candidate'))
    
    # Show candidate registration form (GET request)
    return render_template('auth/register_candidate.html')


@auth_bp.before_app_request
def block_legacy_static_uploads():
    """Do not expose old private profile photos via the app's static endpoint.

    Existing files are not read, moved or deleted. A deployment that serves
    static files directly must also block this directory at its web server.
    """
    if request.endpoint == 'static':
        filename = (request.view_args or {}).get('filename', '')
        normalized = posixpath.normpath(filename.replace('\\', '/')).lstrip('/')
        if normalized == 'uploads' or normalized.startswith('uploads/'):
            abort(404)


@auth_bp.route('/profile-image/<int:user_id>')
def profile_image(user_id):
    """Allow owners/admins and eligible participants viewing approved candidates."""
    viewer = db.session.get(User, session.get('user_id')) if 'user_id' in session else None
    subject = db.session.get(User, user_id)

    if not subject or not is_private_image(subject.profile_image):
        abort(404)
    allowed = bool(viewer and (viewer.id == subject.id or viewer.role == 'admin'))
    if not allowed and subject.role == 'candidate':
        approved = Candidate.query.filter_by(user_id=subject.id, is_approved=True).first()
        if approved:
            # The ballot flow can be entered without a conventional login; reuse
            # its database-backed, verified OTP check rather than trusting a
            # session flag or a user-provided voter ID.
            from routes.voter import has_verified_voting_flow
            allowed = has_verified_voting_flow()
            if not allowed and viewer and viewer.role == 'voter':
                allowed = Voter.query.filter_by(user_id=viewer.id, is_approved=True).first() is not None
            elif not allowed and viewer and viewer.role == 'candidate':
                allowed = Candidate.query.filter_by(user_id=viewer.id, is_approved=True).first() is not None
    if not allowed:
        abort(404)
    response = send_from_directory(
        image_directory(), subject.profile_image, mimetype='image/jpeg',
        max_age=0, conditional=False,
    )
    response.headers['Cache-Control'] = 'private, no-store'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    return response
