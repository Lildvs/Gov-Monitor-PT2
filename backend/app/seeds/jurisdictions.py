"""Seed 52 jurisdictions: 50 states + DC + federal."""

import asyncio

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import async_session
from app.models.jurisdiction import Jurisdiction

JURISDICTIONS = [
    {"name": "Federal", "abbreviation": "US", "type": "federal", "fips_code": None},
    {"name": "District of Columbia", "abbreviation": "DC", "type": "district", "fips_code": "11"},
    {"name": "Alabama", "abbreviation": "AL", "type": "state", "fips_code": "01"},
    {"name": "Alaska", "abbreviation": "AK", "type": "state", "fips_code": "02"},
    {"name": "Arizona", "abbreviation": "AZ", "type": "state", "fips_code": "04"},
    {"name": "Arkansas", "abbreviation": "AR", "type": "state", "fips_code": "05"},
    {"name": "California", "abbreviation": "CA", "type": "state", "fips_code": "06"},
    {"name": "Colorado", "abbreviation": "CO", "type": "state", "fips_code": "08"},
    {"name": "Connecticut", "abbreviation": "CT", "type": "state", "fips_code": "09"},
    {"name": "Delaware", "abbreviation": "DE", "type": "state", "fips_code": "10"},
    {"name": "Florida", "abbreviation": "FL", "type": "state", "fips_code": "12"},
    {"name": "Georgia", "abbreviation": "GA", "type": "state", "fips_code": "13"},
    {"name": "Hawaii", "abbreviation": "HI", "type": "state", "fips_code": "15"},
    {"name": "Idaho", "abbreviation": "ID", "type": "state", "fips_code": "16"},
    {"name": "Illinois", "abbreviation": "IL", "type": "state", "fips_code": "17"},
    {"name": "Indiana", "abbreviation": "IN", "type": "state", "fips_code": "18"},
    {"name": "Iowa", "abbreviation": "IA", "type": "state", "fips_code": "19"},
    {"name": "Kansas", "abbreviation": "KS", "type": "state", "fips_code": "20"},
    {"name": "Kentucky", "abbreviation": "KY", "type": "state", "fips_code": "21"},
    {"name": "Louisiana", "abbreviation": "LA", "type": "state", "fips_code": "22"},
    {"name": "Maine", "abbreviation": "ME", "type": "state", "fips_code": "23"},
    {"name": "Maryland", "abbreviation": "MD", "type": "state", "fips_code": "24"},
    {"name": "Massachusetts", "abbreviation": "MA", "type": "state", "fips_code": "25"},
    {"name": "Michigan", "abbreviation": "MI", "type": "state", "fips_code": "26"},
    {"name": "Minnesota", "abbreviation": "MN", "type": "state", "fips_code": "27"},
    {"name": "Mississippi", "abbreviation": "MS", "type": "state", "fips_code": "28"},
    {"name": "Missouri", "abbreviation": "MO", "type": "state", "fips_code": "29"},
    {"name": "Montana", "abbreviation": "MT", "type": "state", "fips_code": "30"},
    {"name": "Nebraska", "abbreviation": "NE", "type": "state", "fips_code": "31"},
    {"name": "Nevada", "abbreviation": "NV", "type": "state", "fips_code": "32"},
    {"name": "New Hampshire", "abbreviation": "NH", "type": "state", "fips_code": "33"},
    {"name": "New Jersey", "abbreviation": "NJ", "type": "state", "fips_code": "34"},
    {"name": "New Mexico", "abbreviation": "NM", "type": "state", "fips_code": "35"},
    {"name": "New York", "abbreviation": "NY", "type": "state", "fips_code": "36"},
    {"name": "North Carolina", "abbreviation": "NC", "type": "state", "fips_code": "37"},
    {"name": "North Dakota", "abbreviation": "ND", "type": "state", "fips_code": "38"},
    {"name": "Ohio", "abbreviation": "OH", "type": "state", "fips_code": "39"},
    {"name": "Oklahoma", "abbreviation": "OK", "type": "state", "fips_code": "40"},
    {"name": "Oregon", "abbreviation": "OR", "type": "state", "fips_code": "41"},
    {"name": "Pennsylvania", "abbreviation": "PA", "type": "state", "fips_code": "42"},
    {"name": "Rhode Island", "abbreviation": "RI", "type": "state", "fips_code": "44"},
    {"name": "South Carolina", "abbreviation": "SC", "type": "state", "fips_code": "45"},
    {"name": "South Dakota", "abbreviation": "SD", "type": "state", "fips_code": "46"},
    {"name": "Tennessee", "abbreviation": "TN", "type": "state", "fips_code": "47"},
    {"name": "Texas", "abbreviation": "TX", "type": "state", "fips_code": "48"},
    {"name": "Utah", "abbreviation": "UT", "type": "state", "fips_code": "49"},
    {"name": "Vermont", "abbreviation": "VT", "type": "state", "fips_code": "50"},
    {"name": "Virginia", "abbreviation": "VA", "type": "state", "fips_code": "51"},
    {"name": "Washington", "abbreviation": "WA", "type": "state", "fips_code": "53"},
    {"name": "West Virginia", "abbreviation": "WV", "type": "state", "fips_code": "54"},
    {"name": "Wisconsin", "abbreviation": "WI", "type": "state", "fips_code": "55"},
    {"name": "Wyoming", "abbreviation": "WY", "type": "state", "fips_code": "56"},
]


async def seed_jurisdictions(session: AsyncSession | None = None) -> int:
    """Insert jurisdictions if not already present. Returns count inserted."""
    own_session = session is None
    if own_session:
        session = async_session()

    try:
        result = await session.execute(select(Jurisdiction.id))
        if result.scalars().first() is not None:
            return 0

        count = 0
        for entry in JURISDICTIONS:
            session.add(Jurisdiction(**entry))
            count += 1
        await session.commit()
        return count
    finally:
        if own_session:
            await session.close()


async def main() -> None:
    count = await seed_jurisdictions()
    if count:
        print(f"Seeded {count} jurisdictions.")
    else:
        print("Jurisdictions already seeded.")


if __name__ == "__main__":
    asyncio.run(main())
