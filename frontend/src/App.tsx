import { useState } from "react";

export default function App() {
  const [message, setMessage] = useState("");
  const [reply, setReply] = useState("Интерфейс запущен. Подключение банковских mock API ожидает проверки спецификаций.");
  const [busy, setBusy] = useState(false);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!message.trim() || busy) return;
    setBusy(true);
    try {
      const response = await fetch("http://localhost:8000/api/v1/chat/messages", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({session_id: "demo-session", client_id: "synthetic-client-pending", message})
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.detail || "Backend error");
      setReply(result.assistant_message);
    } catch (error) {
      setReply(error instanceof Error ? error.message : "Неизвестная ошибка");
    } finally { setBusy(false); }
  }

  return <main className="shell">
    <header><span className="eyebrow">VADAROD · HACKATHON MVP</span><h1>AI Banking Assistant</h1><p>Прототип агентного помощника для бизнес-банка</p></header>
    <section className="panel"><div className="status">● Backend scaffold</div><p className="reply">{reply}</p>
      <form onSubmit={submit}><input value={message} onChange={e => setMessage(e.target.value)} placeholder="Например: найди последний платёж поставщику"/>
      <button disabled={busy || !message.trim()}>{busy ? "Отправка…" : "Отправить"}</button></form>
    </section><footer>Только синтетические данные. Реальные платежи не выполняются.</footer>
  </main>;
}
