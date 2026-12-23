"""Config defaults.

Runs two ways:
    cd agent && python -m pytest test_config.py -v
    cd agent && python test_config.py          # plain fallback runner
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))

from amphive_agent.config import Config  # noqa: E402


def test_default_broker_is_the_project_domain():
    with mock.patch.dict(os.environ, {"AMPHIVE_GATEWAY_ID": "agent-test"}, clear=True):
        config = Config.from_env()
    assert config.broker_host == "mqtt.amphive.app"
    assert (config.broker_port, config.use_tls) == (8883, True)


if __name__ == "__main__":
    test_default_broker_is_the_project_domain()
    print("ok")
