# ========================================
# VOTER ROUTES - Voter dashboard and voting
# ========================================
# This file contains voter dashboard and voting functionality

from flask import Blueprint, render_template, request, redirect, url_for, session, flash, current_app
from functools import wraps
from datetime import datetime
from hashlib import sha256
import secrets
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from models import db
from models.user import User
from models.voter import Voter
from models.candidate import Candidate
from models.vote import Vote
from utils.results import approved_candidate_totals
from utils.eligibility import parse_policy
from models.otp_log import OtpLog
from models.voting_log import VotingLog
from utils.helpers import generate_otp, get_otp_expiry_time
from utils.profile_images import private_image_url

# Create a blueprint for voter routes
voter_bp = Blueprint('voter', __name__, url_prefix='/voter')

# ===== LOGIN REQUIRED DECORATOR =====
def voter_login_required(f):
    """
    Decorator to check if user is logged in and is a voter
    """
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            flash('Please login first', 'error')
            return redirect(url_for('auth.login'))
        
        user = User.query.get(session['user_id'])
        if not user or user.role != 'voter':
            flash('Access denied. Voters only.', 'error')
            return redirect(url_for('main.index'))
        
        return f(*args, **kwargs)
    return decorated_function

# ===== VOTER DASHBOARD =====
@voter_bp.route('/dashboard')
@voter_login_required
def dashboard():
    """
    Show voter dashboard
    Display voter information and voting status
    """
    # Get voter information
    user = User.query.get(session['user_id'])
    voter = Voter.query.filter_by(user_id=user.id).first()
    
    if not voter:
        flash('Voter profile not found', 'error')
        return redirect(url_for('auth.login'))
    
    # Check if voter is approved
    if not voter.is_approved:
        return render_template('voter/pending_approval.html', voter=voter)
    
    # Get total candidates
    total_candidates = Candidate.query.filter_by(is_approved=True).count()
    
    # Check if voter has already voted
    has_voted = voter.has_voted
    
    return render_template('voter/dashboard.html',
                         voter=voter,
                         user=user,
                         has_voted=has_voted,
                         total_candidates=total_candidates)


# Voting-flow credentials are random and stored only as a hash in the database.
# The session cookie carries a bearer token, not a trusted "OTP verified" flag.
def _flow_hash():
    token = session.get('voting_flow_token')
    if not isinstance(token, str) or len(token) != 43 or not token.isascii():
        return None
    return sha256(token.encode('ascii')).hexdigest()


def _clear_voting_flow():
    for key in ('voting_voter_id', 'voting_flow_token', 'voting_policy', 'voting_email', 'demo_otp'):
        session.pop(key, None)


def _revoke_voting_flow():
    """Invalidate an earlier challenge before starting another one in this session."""
    token_hash = _flow_hash()
    voter_id = session.get('voting_voter_id')
    if token_hash and voter_id:
        OtpLog.query.filter_by(
            voter_id=voter_id, flow_token_hash=token_hash, consumed_at=None
        ).update({OtpLog.consumed_at: datetime.now()}, synchronize_session=False)
    _clear_voting_flow()


def _current_voter():
    """Recheck eligibility at every step, including legacy inconsistent vote flags."""
    policy = parse_policy(current_app.config.get('VOTING_ELIGIBILITY_POLICY'))
    voter_id = session.get('voting_voter_id')
    if (not policy or session.get('voting_policy') != policy.fingerprint
            or not _flow_hash() or not voter_id):
        return None
    voter = db.session.get(Voter, voter_id)
    if (not voter or not voter.is_approved or voter.has_voted
            or not policy.permits(voter.date_of_birth)
            or Vote.query.filter_by(voter_id=voter_id).first()):
        return None
    return voter


def _active_challenge(voter_id):
    """Only the originating flow may use its unexpired, unconsumed OTP record."""
    return OtpLog.query.filter_by(
        voter_id=voter_id,
        flow_token_hash=_flow_hash(),
        consumed_at=None,
    ).filter(OtpLog.expires_at > datetime.now())


def has_verified_voting_flow():
    """True only for the current eligible voter with unexpired verified OTP."""
    voter = _current_voter()
    return bool(voter and _active_challenge(voter.id).filter_by(is_verified=True).first())


def _restart_voting(message):
    _clear_voting_flow()
    flash(message, 'error')
    return redirect(url_for('voter.vote_step1'))


# ===== VOTING PAGE - STEP 1: ENTER VOTER ID =====
@voter_bp.route('/vote', methods=['GET', 'POST'])
def vote_step1():
    """Start a new voting flow for an approved, eligible voter."""
    if request.method == 'POST':
        # Invalidate existing flow credentials before accepting another identifier.
        _revoke_voting_flow()
        db.session.commit()

        policy = parse_policy(current_app.config.get('VOTING_ELIGIBILITY_POLICY'))
        if not policy:
            return _restart_voting('Voting is unavailable until an election eligibility policy is configured.')

        identifier = request.form.get('identifier', '').strip()
        if not identifier:
            flash('Please enter Voter ID or Email', 'error')
            return redirect(url_for('voter.vote_step1'))

        voter = None
        if identifier.startswith('VOTER_'):
            voter = Voter.query.filter_by(voter_id=identifier).first()
        else:
            user = User.query.filter_by(email=identifier, role='voter').first()
            if user:
                voter = Voter.query.filter_by(user_id=user.id).first()

        if not voter:
            flash('Voter ID or Email not found', 'error')
            return redirect(url_for('voter.vote_step1'))
        if not voter.is_approved:
            flash('Your registration is not approved yet', 'error')
            return redirect(url_for('voter.vote_step1'))
        if not policy.permits(voter.date_of_birth):
            flash('You do not meet the configured election eligibility policy.', 'error')
            return redirect(url_for('voter.vote_step1'))
        if voter.has_voted or Vote.query.filter_by(voter_id=voter.id).first():
            flash('You have already voted', 'error')
            return redirect(url_for('voter.vote_step1'))

        session['voting_voter_id'] = voter.id
        session['voting_flow_token'] = secrets.token_urlsafe(32)
        session['voting_policy'] = policy.fingerprint
        return redirect(url_for('voter.vote_step2'))

    return render_template('voter/vote_step1.html')


# ===== VOTING PAGE - STEP 2: OTP VERIFICATION =====
@voter_bp.route('/vote/otp', methods=['GET', 'POST'])
def vote_step2():
    """Generate and verify the OTP for this specific session flow."""
    voter = _current_voter()
    if not voter:
        return _restart_voting('Please start again with an eligible voter ID.')

    voter_id = voter.id
    token_hash = _flow_hash()
    challenge = OtpLog.query.filter_by(
        voter_id=voter_id, flow_token_hash=token_hash
    ).first()

    if challenge:
        if challenge.consumed_at is not None or challenge.expires_at <= datetime.now():
            return _restart_voting('This OTP has expired or was used. Please start again.')
        if challenge.is_verified:
            return redirect(url_for('voter.vote_step3'))

    if request.method == 'POST':
        entered_otp = request.form.get('otp', '').strip()
        if not challenge:
            flash('No OTP generated. Please try again.', 'error')
            return redirect(url_for('voter.vote_step2'))
        if (len(entered_otp) != 6 or not entered_otp.isascii()
                or not entered_otp.isdecimal()
                or not secrets.compare_digest(entered_otp, challenge.otp_code)):
            flash('OTP is incorrect', 'error')
            return redirect(url_for('voter.vote_step2'))

        # Atomic transition: the same session can verify this challenge only once.
        updated = _active_challenge(voter_id).filter_by(is_verified=False).update(
            {OtpLog.is_verified: True}, synchronize_session=False
        )
        if updated != 1:
            db.session.rollback()
            return redirect(url_for('voter.vote_step2'))
        db.session.commit()
        return redirect(url_for('voter.vote_step3'))

    if not challenge:
        challenge = OtpLog(
            voter_id=voter_id,
            flow_token_hash=token_hash,
            otp_code=generate_otp(),
            is_verified=False,
            created_at=datetime.now(),
            expires_at=get_otp_expiry_time(minutes=10),
        )
        db.session.add(challenge)
        try:
            db.session.commit()
        except IntegrityError:
            # Two GET requests for the same flow may race. Use the winning record.
            db.session.rollback()
            challenge = _active_challenge(voter_id).first()
            if not challenge:
                return _restart_voting('Unable to issue OTP. Please start again.')
            if challenge.is_verified:
                return redirect(url_for('voter.vote_step3'))

    # DEMO ONLY: no SMS/email provider is configured. Do not put the OTP in the cookie.
    return render_template('voter/vote_step2.html',
                           voter=voter, demo_otp=challenge.otp_code)


# ===== VOTING PAGE - STEP 3: CAST VOTE =====
@voter_bp.route('/vote/cast', methods=['GET', 'POST'])
def vote_step3():
    """Require a still-valid verified flow before showing or recording a ballot."""
    voter = _current_voter()
    if not voter:
        return _restart_voting('Please start again with an eligible voter ID.')
    voter_id = voter.id
    challenge = _active_challenge(voter_id).filter_by(is_verified=True).first()
    if not challenge:
        flash('Please complete OTP verification first.', 'error')
        return redirect(url_for('voter.vote_step2'))

    if request.method == 'POST':
        try:
            candidate_id = int(request.form.get('candidate_id', ''))
        except (ValueError, TypeError):
            flash('Please select a valid candidate.', 'error')
            return redirect(url_for('voter.vote_step3'))

        try:
            # Consume authorization, claim the voter and increment only an approved
            # candidate atomically; the ballot, tally and audit all commit together.
            now = datetime.now()
            consumed = _active_challenge(voter_id).filter_by(is_verified=True).update(
                {OtpLog.consumed_at: now}, synchronize_session=False
            )
            if consumed != 1:
                db.session.rollback()
                return _restart_voting('The voting authorization has expired or was used.')
            claimed = Voter.query.filter_by(
                id=voter_id, is_approved=True, has_voted=False, date_of_birth=voter.date_of_birth
            ).update(
                {Voter.has_voted: True, Voter.voted_at: now},
                synchronize_session=False,
            )
            if claimed != 1:
                db.session.rollback()
                return _restart_voting('You are no longer eligible to vote.')

            # SQL expression increments the stored count without lost updates.
            incremented = Candidate.query.filter_by(
                id=candidate_id, is_approved=True
            ).update(
                {Candidate.total_votes: db.func.coalesce(Candidate.total_votes, 0) + 1},
                synchronize_session=False,
            )
            if incremented != 1:
                db.session.rollback()
                flash('Invalid candidate selected.', 'error')
                return redirect(url_for('voter.vote_step3'))

            db.session.add(Vote(voter_id=voter_id, candidate_id=candidate_id, voted_at=now))
            db.session.add(VotingLog(
                voter_id=voter_id,
                action='vote_cast',
                details=f'Voted for candidate {candidate_id}',
                ip_address=request.remote_addr,
                created_at=now,
            ))
            db.session.commit()
        except IntegrityError:
            # Unique voter constraint is the final protection against duplicate ballots.
            db.session.rollback()
            return _restart_voting('A vote could not be recorded. Please check your voting status.')
        except SQLAlchemyError:
            db.session.rollback()
            # Avoid putting database exception details or voter data in the response.
            current_app.logger.warning('Voting transaction failed.')
            flash('Unable to record your vote. Please try again.', 'error')
            return redirect(url_for('voter.vote_step3'))

        _clear_voting_flow()
        return redirect(url_for('voter.vote_success'))

    candidates = Candidate.query.filter_by(is_approved=True).all()
    candidate_list = []
    for candidate in candidates:
        user = db.session.get(User, candidate.user_id)
        candidate_list.append({
            'id': candidate.id,
            'name': user.name,
            'party': candidate.party_name,
            'image': private_image_url(user)
        })

    return render_template('voter/vote_step3.html', candidates=candidate_list)

# ===== VOTING SUCCESS PAGE =====
@voter_bp.route('/vote/success')
def vote_success():
    """
    Thank you page after successful voting
    """
    return render_template('voter/vote_success.html')

# ===== VIEW RESULTS =====
@voter_bp.route('/results')
@voter_login_required
def results():
    """
    Show election results to voter
    """
    # Get all approved candidates with their vote counts
    candidates = approved_candidate_totals()
    
    candidate_results = []
    for candidate, user, vote_count in candidates:
        candidate_results.append({
            'id': candidate.id,
            'name': user.name,
            'party': candidate.party_name,
            'votes': vote_count,
            'image': private_image_url(user)
        })
    
    # Sort by votes
    candidate_results.sort(key=lambda x: x['votes'], reverse=True)
    
    total_votes = sum(c['votes'] for c in candidate_results)
    
    return render_template('voter/results.html',
                         candidates=candidate_results,
                         total_votes=total_votes)
