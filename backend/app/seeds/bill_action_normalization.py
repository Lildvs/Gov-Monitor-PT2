"""Seed bill action normalization mapping table.

Maps raw action strings from Congress.gov, OpenStates, and LegiScan
to our unified bill lifecycle stage enum.
"""

import asyncio

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import async_session
from app.models.bill_action_normalization import BillActionNormalization

STAGE_MAPPINGS: list[dict[str, str | float]] = [
    # Congress.gov action strings
    {"source": "congress_gov", "raw_action": "Introduced in House", "normalized_stage": "introduced", "confidence": 1.0},
    {"source": "congress_gov", "raw_action": "Introduced in Senate", "normalized_stage": "introduced", "confidence": 1.0},
    {"source": "congress_gov", "raw_action": "Referred to the Committee", "normalized_stage": "in_committee", "confidence": 0.9},
    {"source": "congress_gov", "raw_action": "Referred to the Subcommittee", "normalized_stage": "in_committee", "confidence": 0.9},
    {"source": "congress_gov", "raw_action": "Committee Consideration and Mark-up Session Held", "normalized_stage": "in_committee", "confidence": 0.95},
    {"source": "congress_gov", "raw_action": "Ordered to be Reported", "normalized_stage": "in_committee", "confidence": 0.9},
    {"source": "congress_gov", "raw_action": "Reported by the Committee", "normalized_stage": "in_committee", "confidence": 0.9},
    {"source": "congress_gov", "raw_action": "Passed House", "normalized_stage": "passed_chamber", "confidence": 1.0},
    {"source": "congress_gov", "raw_action": "Passed Senate", "normalized_stage": "passed_chamber", "confidence": 1.0},
    {"source": "congress_gov", "raw_action": "Passed/Agreed to in House", "normalized_stage": "passed_chamber", "confidence": 1.0},
    {"source": "congress_gov", "raw_action": "Passed/Agreed to in Senate", "normalized_stage": "passed_chamber", "confidence": 1.0},
    {"source": "congress_gov", "raw_action": "Resolving differences", "normalized_stage": "passed_both", "confidence": 0.8},
    {"source": "congress_gov", "raw_action": "Sent to President", "normalized_stage": "enrolled", "confidence": 1.0},
    {"source": "congress_gov", "raw_action": "Presented to President", "normalized_stage": "enrolled", "confidence": 1.0},
    {"source": "congress_gov", "raw_action": "Signed by President", "normalized_stage": "signed", "confidence": 1.0},
    {"source": "congress_gov", "raw_action": "Became Public Law", "normalized_stage": "enacted", "confidence": 1.0},
    {"source": "congress_gov", "raw_action": "Vetoed by President", "normalized_stage": "vetoed", "confidence": 1.0},
    {"source": "congress_gov", "raw_action": "Pocket Vetoed", "normalized_stage": "vetoed", "confidence": 1.0},

    # OpenStates action strings (classification-based)
    {"source": "openstates", "raw_action": "introduction", "normalized_stage": "introduced", "confidence": 1.0},
    {"source": "openstates", "raw_action": "filing", "normalized_stage": "introduced", "confidence": 0.9},
    {"source": "openstates", "raw_action": "referral-committee", "normalized_stage": "in_committee", "confidence": 1.0},
    {"source": "openstates", "raw_action": "committee-passage", "normalized_stage": "in_committee", "confidence": 0.95},
    {"source": "openstates", "raw_action": "committee-passage-favorable", "normalized_stage": "in_committee", "confidence": 0.95},
    {"source": "openstates", "raw_action": "committee-passage-unfavorable", "normalized_stage": "in_committee", "confidence": 0.95},
    {"source": "openstates", "raw_action": "committee-failure", "normalized_stage": "in_committee", "confidence": 0.95},
    {"source": "openstates", "raw_action": "passage", "normalized_stage": "passed_chamber", "confidence": 1.0},
    {"source": "openstates", "raw_action": "failure", "normalized_stage": "passed_chamber", "confidence": 0.8},
    {"source": "openstates", "raw_action": "executive-receipt", "normalized_stage": "enrolled", "confidence": 0.9},
    {"source": "openstates", "raw_action": "executive-signature", "normalized_stage": "signed", "confidence": 1.0},
    {"source": "openstates", "raw_action": "became-law", "normalized_stage": "enacted", "confidence": 1.0},
    {"source": "openstates", "raw_action": "executive-veto", "normalized_stage": "vetoed", "confidence": 1.0},
    {"source": "openstates", "raw_action": "veto-override-passage", "normalized_stage": "enacted", "confidence": 1.0},
    {"source": "openstates", "raw_action": "amendment-introduction", "normalized_stage": "in_committee", "confidence": 0.5},
    {"source": "openstates", "raw_action": "amendment-passage", "normalized_stage": "in_committee", "confidence": 0.5},
    {"source": "openstates", "raw_action": "reading-1", "normalized_stage": "introduced", "confidence": 0.7},
    {"source": "openstates", "raw_action": "reading-2", "normalized_stage": "in_committee", "confidence": 0.7},
    {"source": "openstates", "raw_action": "reading-3", "normalized_stage": "passed_chamber", "confidence": 0.7},

    # LegiScan status codes
    {"source": "legiscan", "raw_action": "Introduced", "normalized_stage": "introduced", "confidence": 1.0},
    {"source": "legiscan", "raw_action": "Engrossed", "normalized_stage": "passed_chamber", "confidence": 0.9},
    {"source": "legiscan", "raw_action": "Enrolled", "normalized_stage": "enrolled", "confidence": 1.0},
    {"source": "legiscan", "raw_action": "Passed", "normalized_stage": "passed_chamber", "confidence": 1.0},
    {"source": "legiscan", "raw_action": "Vetoed", "normalized_stage": "vetoed", "confidence": 1.0},
    {"source": "legiscan", "raw_action": "Failed", "normalized_stage": "passed_chamber", "confidence": 0.7},
    {"source": "legiscan", "raw_action": "Signed", "normalized_stage": "signed", "confidence": 1.0},
    {"source": "legiscan", "raw_action": "Enacted", "normalized_stage": "enacted", "confidence": 1.0},
]


async def seed_bill_action_normalization(session: AsyncSession | None = None) -> int:
    """Insert normalization mappings if table is empty. Returns count inserted."""
    own_session = session is None
    if own_session:
        session = async_session()

    try:
        result = await session.execute(select(BillActionNormalization.id).limit(1))
        if result.scalar_one_or_none() is not None:
            return 0

        count = 0
        for mapping in STAGE_MAPPINGS:
            session.add(BillActionNormalization(**mapping))
            count += 1
        await session.commit()
        return count
    finally:
        if own_session:
            await session.close()


async def main() -> None:
    count = await seed_bill_action_normalization()
    if count:
        print(f"Seeded {count} bill action normalization mappings.")
    else:
        print("Bill action normalization already seeded.")


if __name__ == "__main__":
    asyncio.run(main())
