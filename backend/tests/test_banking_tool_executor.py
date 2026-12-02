import asyncio

from vadarod_agent.models import AgentIntent, ToolCall, ToolName

from app.agent.tool_executor import ToolExecutor


class FakeBank:
    async def get_client_profile(self, client_id):
        return {"client_id": client_id, "name": "Synthetic client"}

    async def list_accounts(self, client_id):
        return [{"accountNumber": "BY**...0010", "accountSuffix": "0010", "clientId": int(client_id)}]

    async def get_account_balance(self, client_id, account_reference):
        if account_reference != "0010":
            raise ValueError("not owned")
        return {
            "accountNumber": "BY**...0010",
            "clientId": int(client_id),
            "currency": {"code": "933", "alphaCode": "BYN"},
            "balance": "100.00",
        }

    async def search_counterparties(self, client_id, query):
        return [{"counterparty_id": "CP-007", "name": query, "account_masked": "BY**...0000"}]

    async def search_documents(self, client_id, filters):
        return [{"id": 123, "docType": "PAYDOCBY", "status": {"id": 17041, "name": "Исполнен"}}]

    async def get_document(self, client_id, document_id):
        return {"id": document_id, "status": {"id": 17041, "name": "Исполнен"}}

    async def get_document_status(self, client_id, document_id):
        return {"id": document_id, "status": {"id": 17041, "name": "Исполнен"}}


def run(coro):
    return asyncio.run(coro)


def test_executor_executes_registered_read_tool_for_session_client():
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


def test_executor_returns_masked_balance_for_owned_account():
    executor = ToolExecutor(FakeBank())
    call = ToolCall(
        tool_name=ToolName.GET_ACCOUNT_BALANCE,
        arguments={"account_id": "0010"},
    )

    result = run(executor.execute(
        call, intent=AgentIntent.FINANCIAL_FORECAST, client_id="2000000020"
    ))

    assert result.success is True
    assert result.data["items"][0]["accountNumber"] == "BY**...0010"
    assert result.data["items"][0]["balance"] == "100.00"


def test_executor_rejects_balance_result_for_another_client():
    class ForeignBank(FakeBank):
        async def get_account_balance(self, client_id, account_reference):
            return {
                "accountNumber": "BY**...0010",
                "clientId": 2000000021,
                "currency": {"code": "933", "alphaCode": "BYN"},
                "balance": "100.00",
            }

    executor = ToolExecutor(ForeignBank())
    call = ToolCall(
        tool_name=ToolName.GET_ACCOUNT_BALANCE,
        arguments={"account_id": "0010"},
    )
    result = run(executor.execute(
        call, intent=AgentIntent.FINANCIAL_FORECAST, client_id="2000000020"
    ))

    assert result.success is False
    assert result.error.code == "CLIENT_SCOPE_MISMATCH"


def test_executor_requires_session_context_before_payment_draft_creation():
    executor = ToolExecutor(FakeBank())
    call = ToolCall(
        tool_name=ToolName.CREATE_PAYMENT_DRAFT,
        arguments={
            "client_id": "2000000020",
            "validated_payment": {
                "account_id": "0010",
                "counterparty": "ООО АСТРА",
                "amount": "10.00",
                "currency": "BYN",
                "purpose": "Оплата",
            },
        },
    )

    result = run(executor.execute(
        call,
        intent=AgentIntent.PREPARE_REPEAT_PAYMENT,
        client_id="2000000020",
    ))

    assert result.success is False
    assert result.error.code == "PAYMENT_DRAFT_CONTEXT_REQUIRED"
