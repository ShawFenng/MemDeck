from memdeck.backends.base import MemoryRecord


def record_to_json(record: MemoryRecord) -> dict:
    return {
        "id": record.id,
        "content": record.content,
        "metadata": record.metadata,
        "created_at": record.created_at.isoformat() if record.created_at else None,
        "updated_at": record.updated_at.isoformat() if record.updated_at else None,
        "user_id": record.user_id,
        "agent_id": record.agent_id,
        "hash": record.hash,
    }
