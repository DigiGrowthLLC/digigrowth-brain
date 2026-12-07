import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import asyncio
import re
from pathlib import Path

import response_ai


def test_handler_gates_on_active_patient_before_ai_turn():
    src = Path(response_ai.__file__).read_text(encoding="utf-8")
    body = src[src.index("async def handle_inbound_sms"):]
    gate = body.index("_is_active_patient(conn")
    assert gate < body.index("_run_agent_turn(")
    assert gate < body.index("sent_today = await conn.fetchval")


def test_alert_texts_owner_once_and_skips_when_recent():
    sent = []

    class Conn:
        def __init__(self, recent):
            self.recent = recent
        async def fetchval(self, q, *a):
            return "+15551230000" if "call_forward_number" in q else self.recent

    async def fake_send(client_id, to, text, stage=None):
        sent.append((to, text, stage))

    orig = response_ai.client_sms.send_client_sms
    response_ai.client_sms.send_client_sms = fake_send
    try:
        asyncio.run(response_ai._alert_active_patient_texted(Conn(None), 6, "+13035550100", {"owner": "Jo"}))
        asyncio.run(response_ai._alert_active_patient_texted(Conn(1), 6, "+13035550100", {"owner": "Jo"}))
    finally:
        response_ai.client_sms.send_client_sms = orig
    assert len(sent) == 1
    assert sent[0][0] == "+15551230000" and sent[0][2] == "escalation_alert"
    assert "Jo" in sent[0][1] and not re.search(r"[—–“”’]", sent[0][1])
