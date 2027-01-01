"""Count recorded ballots for approved candidates, including candidates with zero votes."""
from models import db
from models.candidate import Candidate
from models.user import User
from models.vote import Vote


def approved_candidate_totals():
    totals = (db.session.query(Vote.candidate_id, db.func.count(Vote.id).label('votes'))
              .group_by(Vote.candidate_id).subquery())
    return (db.session.query(Candidate, User, db.func.coalesce(totals.c.votes, 0))
            .join(User, Candidate.user_id == User.id)
            .outerjoin(totals, totals.c.candidate_id == Candidate.id)
            .filter(Candidate.is_approved.is_(True))
            .order_by(db.func.coalesce(totals.c.votes, 0).desc(), Candidate.id)
            .all())
