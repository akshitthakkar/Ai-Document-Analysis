import json
import logging
from io import StringIO

import structlog

from shared.logger.logger import configure_logging, get_logger


def test_structured_logger_emits_json_with_context_fields():
    root_logger = logging.getLogger()
    old_handlers = root_logger.handlers[:]
    old_level = root_logger.level
    old_structlog_config = structlog.get_config()
    output = StringIO()

    try:
        configure_logging(stream=output)
        get_logger("test_logging").info(
            "document_indexed",
            document_id="doc-123",
            chunk_count=4,
        )

        event = json.loads(output.getvalue())
        assert event["event"] == "document_indexed"
        assert event["document_id"] == "doc-123"
        assert event["chunk_count"] == 4
        assert event["level"] == "info"
        assert event["logger"] == "test_logging"
        assert "timestamp" in event
    finally:
        root_logger.handlers[:] = old_handlers
        root_logger.setLevel(old_level)
        structlog.configure(**old_structlog_config)
