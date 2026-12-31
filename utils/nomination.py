"""Predicates shared by election mutations.

The guarded UPDATE/DELETE and the voting transaction both write the Candidate
row. This prevents a vote racing with rejection/removal. Check the stored tally
as well as actual ballots to fail closed on inconsistent legacy records.
"""
from sqlalchemy import exists, func
from models.candidate import Candidate
from models.vote import Vote


def without_ballots(query):
    return query.filter(
        func.coalesce(Candidate.total_votes, 0) == 0,
        ~exists().where(Vote.candidate_id == Candidate.id),
    )


def editable_nomination(query):
    return without_ballots(query).filter(
        Candidate.is_approved.is_(False),
        Candidate.nomination_status != 'approved',
    )
