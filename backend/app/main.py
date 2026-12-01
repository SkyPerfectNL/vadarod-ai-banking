from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

app = FastAPI(title="VADAROD AI Banking Agent API", version="0.1.0")
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173"],
                   allow_methods=["GET", "POST"], allow_headers=["Content-Type", "X-Request-ID"])

class ChatRequest(BaseModel):
    session_id: str = Field(min_length=1)
    message: str = Field(min_length=1, max_length=4000)
    client_id: str = Field(min_length=1)

@app.get("/api/v1/health")
def health():
    return {"status": "ok", "service": "vadarod-ai-banking"}

@app.post("/api/v1/chat/messages")
def chat(payload: ChatRequest):
    if not payload.message.strip():
        raise HTTPException(422, "message must not be empty")
    return {
        "session_id": payload.session_id,
        "message_id": "placeholder",
        "status": "needs_clarification",
        "assistant_message": "Каркас запущен. Mock API ещё не подключены, поэтому я пока не могу достоверно искать операции или готовить платежи.",
        "data": None,
        "required_fields": [],
        "workflow_id": None,
        "request_id": "placeholder"
    }

@app.post("/api/v1/payments/{payment_id}/confirm")
def confirm_payment(payment_id: str):
    # Fail closed until exact sign/send API contract and human approval gate are implemented.
    raise HTTPException(501, "Payment confirmation is disabled in scaffold mode.")

@app.post("/api/v1/payments/{payment_id}/reject")
def reject_payment(payment_id: str):
    return {"payment_id": payment_id, "status": "rejected",
            "message": "Черновик отклонён. Отправка не выполнялась.", "audit_event_id": None}
