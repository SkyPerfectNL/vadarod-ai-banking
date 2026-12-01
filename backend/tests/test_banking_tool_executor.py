import asyncio

from vadarod_agent.models import AgentIntent, ToolCall, ToolName

from app.agent.tool_executor import ToolExecutor


class FakeBank:
    async def get_client_profile(self, client_id):
        return {"Id": int(client_id), "name": "Synthetic client", "accounts": ["BY02TEST"]}

    async def list_accounts(self, client_id):
        return [{"accountNumber": "BY02TEST", "clientId": int(client_id)}]

    async def get_account_balance(self, account_id):
        return {"accountNumber": account_id, "clientId": 2000000020, "balance": "100.00"}

    async def search_counterparties(self, client_id, query, *, unp=None):
        return [{"counterparty_id": "CP-007", "name": query}]

    async def search_documents(self, client_id, filters):
        return [{"id": 123, "docType": "PAYDOCBY"}]

    async def get_document(self, client_id, document_id):
        return {"id": int(document_id), "docType": "PAYDOCBY"}

    async def get_document_status(self, client_id, document_id):
        return {"id": int(document_id), "status": {"id": 17010, "name": "Черновик"}}


def run(coro):
    return asyncio.run(coro)


def test_executor_executes_registered_read_tools_for_session_client():
    executor = ToolExecutor(FakeBank())
    call = ToolCall(
        tool_name=ToolName.SEARCH_COUNTERPARTIES,
        arguments={"client_id": "2000000020", "query": "АСТРА"},
    )

    result = run(executor.execute(
        call, intent=AgentIntent.PREPARE_REPEAT_PAYMENT, client_id="2000000020"
    ))

    assert result.success is True
    assert result.data["items"][0]["counterparty_id"] == "CP-007"


def test_executor_rejects_balance_lookup_for_unowned_account():
    executor = ToolExecutor(FakeBank())
    call = ToolCall(
        tool_name=ToolName.GET_ACCOUNT_BALANCE,
        arguments={"account_id": "BY02NOTOWNED"},
    )

    result = run(executor.execute(
        call, intent=AgentIntent.FINANCIAL_FORECAST, client_id="2000000020"
    ))

    assert result.success is False
    assert result.error.code == "ACCOUNT_SCOPE_MISMATCH"


def test_executor_keeps_payment_signing_and_unimplemented_draft_tools_out():
    executor = ToolExecutor(FakeBank())
    call = ToolCall(
        tool_name=ToolName.CREATE_PAYMENT_DRAFT,
        arguments={"client_id": "2000000020", "validated_payment": {}},
    )

    result = run(executor.execute(
        call, intent=AgentIntent.PREPARE_REPEAT_PAYMENT, client_id="2000000020"
    ))

    assert result.success is False
    assert result.error.code == "TOOL_NOT_ALLOWED"
