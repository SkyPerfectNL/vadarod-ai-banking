from typing import Any, Protocol


class BankingMockAdapter(Protocol):
    """Internal port; values returned here are already reduced and masked."""

    async def get_client_profile(self, client_id: str) -> dict[str, Any]: ...
    async def list_accounts(self, client_id: str) -> list[dict[str, Any]]: ...
    async def get_account_balance(
        self, client_id: str, account_reference: str
    ) -> dict[str, Any]: ...
    async def search_counterparties(
        self, client_id: str, query: str
    ) -> list[dict[str, Any]]: ...
    async def search_documents(
        self, client_id: str, filters: dict[str, Any]
    ) -> list[dict[str, Any]]: ...
    async def get_document(
        self, client_id: str, document_id: str
    ) -> dict[str, Any]: ...
    async def get_document_status(
        self, client_id: str, document_id: str
    ) -> dict[str, Any]: ...
    async def create_payment_draft(
        self, client_id: str, *, doc_type: str, service_type: str,
        customer_creator_id: int, idempotency_key: str
    ) -> dict[str, str]: ...
    async def resolve_payment_details(
        self, client_id: str, *, payer_account_reference: str, counterparty_name: str
    ) -> dict[str, Any]: ...
    async def fill_payment_draft(
        self, client_id: str, document_id: str, *,
        attributes: list[dict[str, Any]], is_favorite: bool | None = None
    ) -> dict[str, Any]: ...
