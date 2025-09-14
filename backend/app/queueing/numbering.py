import uuid

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import TicketCounter


async def next_ticket_number(
    session: AsyncSession, queue_id: uuid.UUID, service_id: uuid.UUID
) -> int:
    """Atomically allocate the next number. Does not commit; the caller does."""
    base = insert(TicketCounter).values(queue_id=queue_id, service_id=service_id, last_number=1)
    stmt = base.on_conflict_do_update(
        index_elements=[TicketCounter.queue_id, TicketCounter.service_id],
        set_={"last_number": TicketCounter.last_number + 1},
    ).returning(TicketCounter.last_number)
    return int((await session.execute(stmt)).scalar_one())
