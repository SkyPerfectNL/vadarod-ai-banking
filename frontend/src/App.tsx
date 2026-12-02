import { FormEvent, useEffect, useMemo, useRef, useState } from "react";

type View = "desk" | "activity" | "payments" | "analytics" | "simulator";
type ApiStatus = "connecting" | "ready" | "missing-token" | "error";
type ApiTransaction = {
  id: string; date?: string | null; amount?: string | number | null;
  currency?: string | null; docType?: string | null;
  counterparty_name?: string | null; purpose?: string | null;
  status?: { id?: number | string | null; name?: string } | null;
  direction?: "inflow" | "outflow";
};
type Transaction = { id: string; date: string; party: string; note: string; amount: number;
  direction?: "inflow" | "outflow"; status: string; ref: string };
type Overview = {
  client: { account_suffix: string };
  balance: string; currency: string;
  metrics: { inflows_month: string; outflows_month: string; period_net: string; planned_documents: number };
  transactions: ApiTransaction[]; updated_at: string;
};
type AgentResponse = { session_id: string; status: string; assistant_message: string;
  data?: Record<string, unknown> | null; required_fields?: string[];
  workflow_id?: string | null; request_id?: string };
type ChatMessage = { id: string; role: "user" | "assistant" | "system"; text: string;
  status?: string; data?: Record<string, unknown> | null };
type WhatIfResult = {
  type: "what_if_simulation"; account_suffix: string; currency: string;
  balance_before: string; additional_expense: string; balance_after_scenario: string;
  delta: string; reserve_amount: string | null;
  reserve_status: "not_configured" | "below_reserve" | "at_or_above_reserve";
  calculation: string; assumptions: string[];
  banking_state_changed: boolean;
};

type HistoricalForecastResult = {
  type: "historical_run_rate_forecast"; account_suffix: string; currency: string;
  balance: string; historical_outflow: string; average_daily_outflow: string;
  horizon_days: number; projected_outflow: string; projected_balance: string;
  reserve_amount: string | null; reserve_status: string;
  history_period: { from: string; to: string };
  source_document_ids: string[]; document_count: number;
  assumptions: string[]; banking_state_changed: boolean;
};

type ReviewPayment = {
  id: string; status: string; amount: string; currency: string;
  counterparty_name: string; counterparty_account_masked: string;
  payer_account_masked: string; purpose: string; source_document_id?: string;
  review_fingerprint: string; expires_at: string; version: number;
};

const env = (import.meta as ImportMeta & { env?: Record<string, string | undefined> }).env ?? {};
const API_BASE = (env.VITE_API_BASE_URL || "http://127.0.0.1:8000").replace(/\/$/, "");
const DEMO_TOKEN = env.VITE_VADAROD_DEMO_TOKEN || "";
const DEMO_CLIENT_ID = env.VITE_VADAROD_DEMO_CLIENT_ID || "2000000021";

async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("Content-Type", "application/json");
  if (DEMO_TOKEN) headers.set("Authorization", `Bearer ${DEMO_TOKEN}`);
  const response = await fetch(`${API_BASE}${path}`, { ...init, headers });
  let body: Record<string, unknown> = {};
  try { body = await response.json() as Record<string, unknown>; } catch { /* empty response */ }
  if (!response.ok) {
    const error = body.error as { message?: string } | undefined;
    throw new Error(error?.message || `Ошибка API: HTTP ${response.status}`);
  }
  return body as T;
}

function parseWhatIfExpense(
  message: string,
  defaultCurrency: string,
): { amount: string; currency: string; reserve: string | null } | null {
  // JavaScript's \w is ASCII-only. Russian verb endings need explicit Cyrillic ranges.
  const expenseVerb = "(?:потрат[а-яё]*|трат[а-яё]*|расход[а-яё]*|спис[а-яё]*|добав[а-яё]*)";
  const isScenarioQuestion = /(?:что будет|если|что изменится|смогу ли|хватит ли)/i.test(message)
    && new RegExp(expenseVerb, "i").test(message);
  const isNegated = new RegExp("(?:^|[^а-яё])не\\s+(?:(?:будем|станем|планируем|собираемся)\\s+)?" + expenseVerb, "i").test(message);
  const hasAmbiguousRuble = /(?:^|[^а-яё])руб[а-яё]*/i.test(message)
    && !/(?:BYN|EUR|USD|RUB|белорусск[а-яё]*|российск[а-яё]*)/i.test(message);
  if (!isScenarioQuestion || hasAmbiguousRuble) return null;

  const match = new RegExp(
    expenseVerb + "\\s+(?:ещ[а-яё]*\\s+)?(?<amount>\\d[\\d \u00a0]*(?:[,.]\\d{1,2})?)\\s*" +
    "(?<currency>BYN|EUR|USD|RUB|белорусск[а-яё]*\\s+руб[а-яё]*|российск[а-яё]*\\s+руб[а-яё]*|евро|доллар[а-яё]*)?",
    "i",
  ).exec(message);
  if (!match?.groups?.amount) return null;

  const amount = match.groups.amount.replace(/[ \u00a0]/g, "").replace(",", ".");
  if (!/^\d+(?:\.\d{1,2})?$/.test(amount) || !Number.isFinite(Number(amount)) || Number(amount) < 0 || (Number(amount) === 0 && !isNegated)) {
    return null;
  }

  const rawCurrency = (match.groups.currency || defaultCurrency).toUpperCase();
  let currency = rawCurrency;
  if (rawCurrency.startsWith("БЕЛОРУССК")) currency = "BYN";
  else if (rawCurrency.startsWith("РОССИЙСК")) currency = "RUB";
  else if (rawCurrency === "ЕВРО") currency = "EUR";
  else if (rawCurrency.startsWith("ДОЛЛАР")) currency = "USD";

  const reserveMatch = /(?:резерв|минимальный остаток)\s*(?:не ниже|в размере|:)?\s*(?<reserve>\d[\d \u00a0]*(?:[,.]\d{1,2})?)\s*(?<reserveCurrency>BYN|EUR|USD|RUB|белорусск[а-яё]*\s+руб[а-яё]*|российск[а-яё]*\s+руб[а-яё]*|евро|доллар[а-яё]*)?/i.exec(message);
  const reserve = reserveMatch?.groups?.reserve
    ? reserveMatch.groups.reserve.replace(/[ \u00a0]/g, "").replace(",", ".")
    : null;
  const rawReserveCurrency = reserveMatch?.groups?.reserveCurrency?.toUpperCase();
  const reserveCurrency = rawReserveCurrency?.startsWith("БЕЛОРУССК")
    ? "BYN"
    : rawReserveCurrency?.startsWith("РОССИЙСК")
      ? "RUB"
      : rawReserveCurrency === "ЕВРО"
        ? "EUR"
        : rawReserveCurrency?.startsWith("ДОЛЛАР")
          ? "USD"
          : rawReserveCurrency;
  if (
    (reserve !== null && (!/^\d+(?:\.\d{1,2})?$/.test(reserve) || !Number.isFinite(Number(reserve))))
    || (reserveCurrency !== undefined && reserveCurrency !== currency)
  ) {
    return null;
  }
  return { amount: isNegated ? "0.00" : amount, currency, reserve };
}

function recoveryHint(message: string): string {
  const normalized = message.toLowerCase();
  if (/не найдено|не найден|нет совпаден/.test(normalized)) {
    return "Проверьте точное написание контрагента, расширьте период поиска или снимите один из фильтров. Поиск не изменяет банковские документы.";
  }
  if (/не настроен|not configured/.test(normalized)) {
    return "Следующий шаг: проверьте подключение банковского сервиса. До восстановления соединения финансовые данные недоступны.";
  }
  if (/таймаут|не ответил|временно недоступ/.test(normalized)) {
    return "Следующий шаг: проверьте доступность банковского API и повторите запрос чтения позже. Если выполнялось создание черновика, не повторяйте его до сверки статуса документа.";
  }
  if (/некорректн|не прошли проверку|invalid/.test(normalized)) {
    return "Следующий шаг: проверьте формат суммы, валюты, даты и реквизитов. Запрос остановлен до использования непроверенных параметров.";
  }
  if (/подтверждение платежей отключено|payment_confirmation_disabled/.test(normalized)) {
    return "Подтверждение, подписание и отправка платежей в текущей версии отключены. Можно просмотреть подготовленный черновик, но нельзя отправить его в банк.";
  }
  return "Проверьте параметры запроса и журнал действий. Если ошибка повторяется, передайте request ID оператору поддержки.";
}

function formatMoney(value: number | string, currency = "BYN", signed = false): string {
  const number = Number(value);
  if (!Number.isFinite(number)) return "—";
  const formatted = new Intl.NumberFormat("ru-RU", { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(Math.abs(number));
  const sign = signed ? (number < 0 ? "−" : "+") : "";
  return `${sign}${formatted} ${currency}`;
}

function mapTransaction(item: ApiTransaction, index: number): Transaction {
  const amount = Number(item.amount ?? 0);
  const date = item.date ? new Date(`${item.date}T12:00:00`) : null;
  const dateLabel = date && !Number.isNaN(date.getTime())
    ? new Intl.DateTimeFormat("ru-RU", { day: "2-digit", month: "short" }).format(date)
    : "Дата не указана";
  // PAYDOCBY is the organiser's Belarusian payment-order document type:
  // the client is the payer and the named counterparty is the beneficiary.
  // This is a display classification only, never forecast evidence.
  const direction = item.direction ?? (item.docType === "PAYDOCBY" ? "outflow" : undefined);
  return {
    id: String(item.id || index + 1), date: dateLabel,
    party: item.counterparty_name || "Контрагент не указан",
    note: item.purpose || "Банковский документ",
    amount: direction === "outflow" ? -Math.abs(amount) : direction === "inflow" ? Math.abs(amount) : amount,
    direction, status: item.status?.name || "Получено",
    ref: String(item.id || `ОПЕРАЦИЯ-${index + 1}`),
  };
}

function resultStatusLabel(status: string): string {
  if (status === "completed") return "ВЫПОЛНЕНО";
  if (status === "failed") return "ОШИБКА";
  if (status === "needs_clarification") return "НУЖНО УТОЧНЕНИЕ";
  return status.toUpperCase();
}

function statusLabel(status: ApiStatus): string {
  if (status === "ready") return "СИСТЕМА АКТИВНА";
  if (status === "connecting") return "СОЕДИНЕНИЕ";
  if (status === "missing-token") return "ТРЕБУЕТСЯ ПОДКЛЮЧЕНИЕ";
  return "НЕТ СОЕДИНЕНИЯ";
}

function App() {
  const [view, setView] = useState<View>("desk");
  const [query, setQuery] = useState("");
  const [search, setSearch] = useState("");
  const [transactions, setTransactions] = useState<Transaction[]>([]);
  const [overview, setOverview] = useState<Overview | null>(null);
  const [apiStatus, setApiStatus] = useState<ApiStatus>(DEMO_TOKEN ? "connecting" : "missing-token");
  const [apiError, setApiError] = useState("");
  const [busy, setBusy] = useState(false);
  const [scenarioAmount, setScenarioAmount] = useState("20000");
  const [scenarioReserve, setScenarioReserve] = useState("5000");
  const [scenarioBusy, setScenarioBusy] = useState(false);
  const [scenarioError, setScenarioError] = useState("");
  const [scenarioResult, setScenarioResult] = useState<WhatIfResult | null>(null);
  const [paymentBusyId, setPaymentBusyId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([
    { id: "welcome", role: "assistant", text: "Я BLACKBOX, финансовый помощник VADAROD. Помогаю анализировать остатки и операции, проверять контрагентов, моделировать финансовые сценарии и подготавливать платёжные документы. Опишите задачу обычным языком." },
  ]);
  const sessionRef = useRef("");
  const chatEndRef = useRef<HTMLDivElement>(null);

  const filtered = useMemo(
    () => transactions.filter(t => [t.party, t.note, t.ref].join(" ").toLowerCase().includes(search.toLowerCase())),
    [search, transactions],
  );

  const ensureSession = async (): Promise<string> => {
    if (sessionRef.current) return sessionRef.current;
    const session = await api<{ session_id: string }>("/api/v1/chat/sessions", {
      method: "POST", body: JSON.stringify({ client_id: DEMO_CLIENT_ID }),
    });
    sessionRef.current = session.session_id;
    return session.session_id;
  };

  useEffect(() => {
    let active = true;
    const bootstrap = async () => {
      if (!DEMO_TOKEN) {
        setApiStatus("missing-token");
        setApiError("Не удалось установить защищённое соединение с банковским сервисом.");
        return;
      }
      try {
        const health = await api<{ demo_mode?: boolean }>("/api/v1/health");
        if (!health.demo_mode) throw new Error("Банковский контур временно недоступен.");
        const session = await api<{ session_id: string }>("/api/v1/chat/sessions", {
          method: "POST", body: JSON.stringify({ client_id: DEMO_CLIENT_ID }),
        });
        const data = await api<Overview>("/api/v1/demo/overview");
        if (!active) return;
        sessionRef.current = session.session_id;
        setOverview(data);
        setTransactions(data.transactions.map(mapTransaction));
        setApiStatus("ready");
        setApiError("");
      } catch (error) {
        if (!active) return;
        setApiStatus("error");
        setApiError(error instanceof Error ? error.message : "Не удалось подключиться к backend.");
      }
    };
    void bootstrap();
    return () => { active = false; };
  }, []);

  useEffect(() => { chatEndRef.current?.scrollIntoView({ behavior: "smooth", block: "end" }); }, [messages, busy]);

  const runQuery = async (text = query) => {
    const message = text.trim();
    if (!message || busy) return;
    setQuery("");
    setMessages(previous => [...previous, { id: `u-${Date.now()}`, role: "user", text: message }]);
    setBusy(true);
    try {
      const explainCommand = /^(?:объясни(?:ть)?|расскажи|покажи)\s+(?:мне\s+)?последн(?:ее|ий)\s+(?:действие|шаг)\??$/i.test(message)
        || /^что\s+ты\s+сделал\??$/i.test(message);
      const currentSession = await ensureSession();
      const scenario = parseWhatIfExpense(message, overview?.currency || "BYN");
      if (scenario) {
        const simulation = await api<WhatIfResult>("/api/v1/simulations/what-if", {
          method: "POST",
          body: JSON.stringify({
            session_id: currentSession,
            additional_expense: scenario.amount,
            currency: scenario.currency,
            reserve_amount: scenario.reserve,
          }),
        });
        const responseText = (
          "" +
          (Number(simulation.additional_expense) === 0
            ? "Дополнительная трата не производится. "
            : `После дополнительной траты ${formatMoney(simulation.additional_expense, simulation.currency)} `) +
          `Остаток ${Number(simulation.additional_expense) === 0 ? "останется" : "составит"} ${formatMoney(simulation.balance_after_scenario, simulation.currency, true)}. ` +
          "Это сценарная оценка. Фактический остаток и банковские документы не изменяются."
        );
        setMessages(previous => [...previous, {
          id: `a-${Date.now()}`, role: "assistant",
          text: responseText, status: "completed", data: simulation,
        }]);
        return;
      }
      const asksForecast = /прогноз|спрогнозируй|оценк[ауы]\s+остатка/i.test(message);
      if (asksForecast) {
        const numericDays = /на\s+(7|14|30)\s*(?:дн(?:ей|я)?)/i.exec(message);
        const horizonDays = numericDays
          ? Number(numericDays[1])
          : /две?\s+недел|двух\s+недел/i.test(message) ? 14
            : /месяц|30\s*дн/i.test(message) ? 30 : 7;
        const forecast = await api<HistoricalForecastResult>("/api/v1/forecasts/historical-run-rate", {
          method: "POST",
          body: JSON.stringify({ session_id: currentSession, horizon_days: horizonDays }),
        });
        setMessages(previous => [...previous, {
          id: \`a-\${Date.now()}\`, role: "assistant",
          text: \`По историческому темпу расходов расчётный остаток через \${horizonDays} дней составит \${formatMoney(forecast.projected_balance, forecast.currency)}. Это оценка, а не гарантированный прогноз.\`,
          status: "completed", data: forecast,
        }]);
        return;
      }
      if (explainCommand) {
        const explanation = await api<AgentResponse>(
          `/api/v1/activity/explain?session_id=${encodeURIComponent(currentSession)}`,
        );
        setMessages(previous => [...previous, {
          id: `a-${Date.now()}`, role: "assistant",
          text: explanation.assistant_message, status: "completed",
          data: explanation.data ?? null,
        }]);
        return;
      }
      const result = await api<AgentResponse>("/api/v1/chat/messages", {
        method: "POST",
        body: JSON.stringify({ session_id: currentSession, client_id: DEMO_CLIENT_ID, message }),
      });
      const data = result.data ?? null;
      if (data?.type === "transactions" && Array.isArray(data.transactions)) {
        setTransactions((data.transactions as ApiTransaction[]).map(mapTransaction));
      }
      if (data?.type === "financial_forecast" && Array.isArray(data.source_documents)) {
        setTransactions((data.source_documents as ApiTransaction[]).map(mapTransaction));
      }
      const assistantMessage = (
        data?.type === "transactions"
        && Array.isArray(data.transactions)
        && data.transactions.length === 0
      )
        ? `${result.assistant_message} ${recoveryHint(result.assistant_message)}`
        : result.status === "failed"
          ? `${result.assistant_message} ${recoveryHint(result.assistant_message)}`
          : result.assistant_message;
      setMessages(previous => [...previous, {
        id: `a-${Date.now()}`, role: "assistant",
        text: assistantMessage, status: result.status, data,
      }]);
    } catch (error) {
      const messageText = error instanceof Error ? error.message : "Запрос не выполнен.";
      const recovery = recoveryHint(messageText);
      setMessages(previous => [...previous, {
        id: `e-${Date.now()}`, role: "assistant",
        text: `Не удалось выполнить запрос: ${messageText} ${recovery}`,
        status: "failed",
      }]);
      setApiError(messageText);
    } finally { setBusy(false); }
  };

  const createReviewDraft = async (source: ApiTransaction) => {
    if (!source.id || paymentBusyId) return;
    setPaymentBusyId(source.id);
    try {
      const currentSession = await ensureSession();
      const result = await api<{ payment: ReviewPayment }>("/api/v1/payments/drafts/from-document", {
        method: "POST",
        body: JSON.stringify({ session_id: currentSession, source_document_id: source.id }),
      });
      setMessages(previous => [...previous, {
        id: \`a-\${Date.now()}\`, role: "assistant", status: "awaiting_confirmation",
        text: "Внутренний черновик сохранён. Проверьте все реквизиты ниже. Его можно отклонить; банковская отправка не выполняется.",
        data: { type: "payment_draft", payment: result.payment },
      }]);
    } catch (error) {
      const message = error instanceof Error ? error.message : "Не удалось создать черновик для проверки.";
      setMessages(previous => [...previous, {
        id: \`e-\${Date.now()}\`, role: "assistant", status: "failed",
        text: \`Черновик не создан: \${message}\`,
      }]);
    } finally {
      setPaymentBusyId(null);
    }
  };

  const rejectReviewDraft = async (paymentId: string) => {
    if (paymentBusyId) return;
    setPaymentBusyId(paymentId);
    try {
      const result = await api<{ status: string; message: string }>(\`/api/v1/payments/\${encodeURIComponent(paymentId)}/reject\`, {
        method: "POST",
        body: JSON.stringify({ reason: "user_rejected" }),
      });
      setMessages(previous => [
        ...previous.map(item => {
          if (item.data?.type !== "payment_draft") return item;
          const payment = item.data.payment as ReviewPayment | undefined;
          return payment?.id === paymentId
            ? { ...item, data: { ...item.data, payment: { ...payment, status: result.status } } }
            : item;
        }),
        { id: \`a-\${Date.now()}\`, role: "assistant", status: "completed", text: result.message },
      ]);
    } catch (error) {
      const message = error instanceof Error ? error.message : "Не удалось отклонить черновик.";
      setMessages(previous => [...previous, {
        id: \`e-\${Date.now()}\`, role: "assistant", status: "failed",
        text: \`Отклонение не выполнено: \${message}\`,
      }]);
    } finally {
      setPaymentBusyId(null);
    }
  };

  const submit = (event: FormEvent<HTMLFormElement>) => { event.preventDefault(); void runQuery(); };

  const runWhatIf = async () => {
    if (scenarioBusy || apiStatus !== "ready") return;
    setScenarioBusy(true);
    setScenarioError("");
    setScenarioResult(null);
    try {
      const currentSession = await ensureSession();
      const result = await api<WhatIfResult>("/api/v1/simulations/what-if", {
        method: "POST",
        body: JSON.stringify({
          session_id: currentSession,
          additional_expense: scenarioAmount,
          currency: overview?.currency || "BYN",
          reserve_amount: scenarioReserve.trim() ? scenarioReserve : null,
        }),
      });
      setScenarioResult(result);
    } catch (error) {
      setScenarioError(error instanceof Error ? error.message : "Не удалось рассчитать сценарий.");
    } finally {
      setScenarioBusy(false);
    }
  };

  return <div className="od-shell">
    <header className="od-header">
      <a className="od-brand" href="#" onClick={event => event.preventDefault()}><span>VADAROD</span><small>BLACKBOX</small></a>
      <nav className="od-nav" aria-label="Разделы">
        <button className={view === "desk" ? "active" : ""} onClick={() => setView("desk")}>Обзор</button>
        <button className={view === "activity" ? "active" : ""} onClick={() => setView("activity")}>Операции</button>
        <button className={view === "payments" ? "active" : ""} onClick={() => setView("payments")}>Платежи</button>
        <button className={view === "analytics" ? "active" : ""} onClick={() => setView("analytics")}>Аналитика</button>
        <button className={view === "simulator" ? "active" : ""} onClick={() => setView("simulator")}>Сценарии</button>
      </nav>
      <div className="od-header-right">
        <span className={`od-environment od-connection od-connection--${apiStatus}`}><i />{statusLabel(apiStatus)}</span>
        <span className="od-avatar">VD</span><span className="od-user">Финансовый контур</span>
      </div>
    </header>
    <main className="od-main">
      <div className="od-page-head">
        <div>
          <div className="od-overline">BLACKBOX <span>/</span> ИНТЕЛЛЕКТУАЛЬНЫЙ ФИНАНСОВЫЙ КОНТРОЛЬ</div>
          <h1>{view === "desk" ? "Обзор" : view === "activity" ? "Журнал операций" : view === "payments" ? "Платежи" : view === "simulator" ? "Сценарии" : "Аналитика"}</h1>
          <p>{view === "desk" ? "Финансовая картина организации и интеллектуальный помощник." : view === "activity" ? "Контроль движения средств и история банковских документов." : view === "payments" ? "Подготовка и контроль платёжных документов." : view === "simulator" ? "Оценка влияния финансовых решений на доступный остаток." : "Финансовые показатели и история операций."}</p>
        </div>
        <div className="od-date">ФИНАНСОВЫЙ КОНТУР · {overview?.currency || "BYN"}</div>
      </div>
      {apiError && <div className="od-api-alert"><strong>{apiStatus === "missing-token" ? "Требуется подключение" : "Проблема соединения"}</strong><span>{apiError}</span></div>}

      {view === "desk" && <>
        <section className="od-command">
          <div className="od-command-label">
            <div className="od-command-mark">B</div>
            <div><strong>BLACKBOX · Финансовый помощник</strong><small>Анализ, моделирование и подготовка операций с контролем доступа и подтверждений.</small></div>
          </div>
          <form onSubmit={submit} className="od-command-form">
            <input value={query} onChange={event => setQuery(event.target.value)} placeholder="Например: найди последний платёж поставщику..." disabled={busy || apiStatus !== "ready"} />
            <button type="submit" disabled={busy || apiStatus !== "ready"}>{busy ? "Обрабатываю…" : "Выполнить"}</button>
          </form>
          <div className="od-shortcuts">
            <span>ПОПРОБУЙТЕ</span>
            <button disabled={busy || apiStatus !== "ready"} onClick={() => void runQuery("Найди последний платёж")}>Последний платёж</button>
            <button disabled={busy || apiStatus !== "ready"} onClick={() => void runQuery("Покажи операции с 01.11.2026 по 30.11.2026")}>Операции за ноябрь</button>
            <button disabled={busy || apiStatus !== "ready"} onClick={() => void runQuery("Покажи документы по ООО Дельта")}>Документы по Дельта</button>
            <button disabled={busy || apiStatus !== "ready"} onClick={() => void runQuery("Подготовь повторный платёж поставщику ООО Эпсилон")}>Повтор платежа</button>
            <button disabled={busy || apiStatus !== "ready"} onClick={() => void runQuery("Объясни последнее действие")}>Объяснить последнее действие</button>
            <button disabled={busy || apiStatus !== "ready"} onClick={() => void runQuery("Построй прогноз остатка на 7 дней")}>Прогноз на 7 дней</button>
          </div>
          <div className="od-chat-log" aria-live="polite">
            {messages.map(item => <article className={`od-chat-message od-chat-message--${item.role}`} key={item.id}>
              <div className="od-chat-avatar">{item.role === "user" ? "ВЫ" : item.role === "assistant" ? "B" : "i"}</div>
              <div className="od-chat-body">
                <div className="od-chat-meta">{item.role === "user" ? "ПОЛЬЗОВАТЕЛЬ" : item.role === "assistant" ? "BLACKBOX" : "СИСТЕМА"}{item.status && <span className={`od-result-status od-result-status--${item.status}`}>{resultStatusLabel(item.status)}</span>}</div>
                <p>{item.text}</p>
                {item.data && <AgentData data={item.data} onCreateDraft={createReviewDraft} onRejectDraft={rejectReviewDraft} paymentBusyId={paymentBusyId} />}
              </div>
            </article>)}
            {busy && <div className="od-agent-thinking"><span /><span /><span /> BLACKBOX выполняет сценарий</div>}
            <div ref={chatEndRef} />
          </div>
          <div className="od-chat-foot"><span>BLACKBOX · ФИНАНСОВЫЙ АССИСТЕНТ</span><span>КОНТРОЛЬ ПЕРЕД ДЕЙСТВИЕМ</span></div>
        </section>

        <div className="od-work-grid">
          <section className="od-ledger">
            <div className="od-section-head"><div><span className="od-overline">ДВИЖЕНИЕ СРЕДСТВ</span><h2>Последние операции</h2></div><button className="od-text-button" onClick={() => setView("activity")}>Весь журнал</button></div>
            <TransactionList rows={transactions.slice(0, 5)} />
          </section>
          <aside className="od-rail">
            <BalancePanel overview={overview} />
            <section className="od-pending">
              <div className="od-overline">ПЛАТЁЖНЫЕ ИНСТРУМЕНТЫ</div>
              <h3>Повтор последнего платежа</h3><div className="od-pending-party">{overview?.transactions[0]?.counterparty_name || "Нет операций"}</div>
              <div className="od-pending-amount">{overview?.transactions[0]?.amount ? formatMoney(overview.transactions[0].amount, "BYN") : "—"}</div>
              <p>Номер документа: {overview?.transactions[0]?.id || "—"}</p>
              <button onClick={() => overview?.transactions[0]?.counterparty_name && void runQuery(`Подготовь повторный платёж поставщику ${overview.transactions[0].counterparty_name}`)} disabled={busy || apiStatus !== "ready" || !overview?.transactions[0]?.counterparty_name}>Найти исходный платёж</button>
              <small className="od-note">Проверьте получателя, сумму и назначение перед подготовкой документа.</small>
            </section>
            <div className="od-safety"><strong>Контроль действий</strong><p>BLACKBOX проверяет параметры операций и формирует предложения. Платёжные действия требуют отдельного подтверждения.</p></div>
          </aside>
        </div>
      </>}

      {view === "activity" && <section className="od-ledger od-ledger-full">
        <div className="od-section-head"><div><span className="od-overline">ОПЕРАЦИОННЫЙ ЖУРНАЛ · BYN</span><h2>Операции компании</h2></div><label className="od-search"><span>⌕</span><input value={search} onChange={event => setSearch(event.target.value)} placeholder="Поиск по контрагенту или назначению" /></label></div>
        <TransactionList rows={filtered} />
        <div className="od-list-foot">Показано {filtered.length} из {transactions.length} операций</div>
      </section>}

      {view === "payments" && <div className="od-extra-grid od-payments-view">
        <section className="od-ledger od-extra-panel">
          <div className="od-section-head"><div><span className="od-overline">ИСТОРИЯ ПЛАТЕЖЕЙ</span><h2>Последние движения</h2></div><span className="od-view-tag">BYN · {transactions.length} записей</span></div>
          <TransactionList rows={transactions} />
        </section>
        <aside className="od-rail od-payment-rail">
          <section className="od-pending od-pending-feature">
            <div className="od-overline">ПОДГОТОВКА ЧЕРНОВИКА</div><h3>Повтор предыдущего платежа</h3>
            <div className="od-pending-party">{overview?.transactions[0]?.counterparty_name || "Нет операций"}</div>
            <div className="od-pending-amount">{overview?.transactions[0]?.amount ? formatMoney(overview.transactions[0].amount, "BYN") : "—"}</div>
            <p>Номер документа: {overview?.transactions[0]?.id || "—"}</p>
            <button disabled={busy || apiStatus !== "ready" || !overview?.transactions[0]?.counterparty_name} onClick={() => void runQuery(`Подготовь повторный платёж поставщику ${overview?.transactions[0]?.counterparty_name}`)}>Проверить через BLACKBOX</button>
            <small className="od-note">Предложение не отправлено. Проверьте реквизиты перед подтверждением.</small>
          </section>
          <div className="od-safety"><strong>Подтверждение</strong><p>Каждый платёжный документ требует проверки реквизитов и подтверждения уполномоченным пользователем.</p></div>
        </aside>
      </div>}

      {view === "analytics" && <AnalyticsView overview={overview} />}

      {view === "simulator" && <section className="od-ledger od-simulator">
        <div className="od-section-head">
          <div><span className="od-overline">WHAT-IF · МОДЕЛИРОВАНИЕ БЕЗ ИЗМЕНЕНИЯ БАНКА</span><h2>Что будет, если появится дополнительная трата?</h2></div>
          <span className="od-view-tag">Счёт ···· {overview?.client.account_suffix || "—"}</span>
        </div>
        <div className="od-simulator-layout">
          <div className="od-simulator-form">
            <label htmlFor="scenario-expense">Дополнительная разовая трата · {overview?.currency || "BYN"}</label>
            <input id="scenario-expense" type="number" min="0.01" step="0.01" value={scenarioAmount} onChange={event => setScenarioAmount(event.target.value)} />
            <label htmlFor="scenario-reserve">Минимальный остаток, который нужно сохранить · {overview?.currency || "BYN"}</label>
            <input id="scenario-reserve" type="number" min="0" step="0.01" value={scenarioReserve} onChange={event => setScenarioReserve(event.target.value)} placeholder="Не задавать резерв" />
            <small>Счёт и валюта проверяются backend. Если оставить резерв пустым, будет рассчитан только новый остаток.</small>
            <button onClick={() => void runWhatIf()} disabled={scenarioBusy || apiStatus !== "ready" || !scenarioAmount || Number(scenarioAmount) <= 0}>
              {scenarioBusy ? "Рассчитываю…" : "Рассчитать сценарий"}
            </button>
            {scenarioError && <div className="od-scenario-error">{scenarioError}</div>}
          </div>
          <div className="od-simulator-explainer">
            <span className="od-overline">КАК СЧИТАЕТ BLACKBOX</span>
            <strong>Текущий остаток − дополнительная трата = остаток после сценария</strong>
            <p>Расчёт учитывает текущий остаток и заданное изменение. Будущие поступления и обязательства учитываются только при наличии подтверждённых данных.</p>
            <p>Симуляция не создаёт платёжный документ, не обращается к операциям списания и не меняет банковские данные.</p>
          </div>
        </div>
        {scenarioResult && <div className="od-scenario-result">
          <div className="od-overline">РЕЗУЛЬТАТ СЦЕНАРИЯ</div>
          <div className="od-scenario-metrics">
            <div><small>ОСТАТОК ДО</small><strong>{formatMoney(scenarioResult.balance_before, scenarioResult.currency)}</strong></div>
            <div><small>ДОПОЛНИТЕЛЬНАЯ ТРАТА</small><strong className="od-scenario-negative">−{formatMoney(scenarioResult.additional_expense, scenarioResult.currency)}</strong></div>
            <div><small>ОСТАТОК ПОСЛЕ</small><strong>{formatMoney(scenarioResult.balance_after_scenario, scenarioResult.currency, true)}</strong></div>
            <div><small>ЗАДАННЫЙ РЕЗЕРВ</small><strong>{scenarioResult.reserve_amount ? formatMoney(scenarioResult.reserve_amount, scenarioResult.currency) : "Не задан"}</strong></div>
          </div>
          <div className={`od-scenario-status od-scenario-status--${scenarioResult.reserve_status}`}>
            {scenarioResult.reserve_status === "below_reserve"
              ? "ВНИМАНИЕ: после этой траты остаток будет ниже заданного резерва."
              : scenarioResult.reserve_status === "at_or_above_reserve"
                ? "После этой траты остаток останется не ниже заданного резерва."
                : "Резерв не задан. Показан только расчёт нового остатка."}
          </div>
          <div className="od-scenario-assumptions">
            <strong>Допущения и ограничения</strong>
            {scenarioResult.assumptions.map(item => <p key={item}>• {item}</p>)}
          </div>
          <small className="od-data-note">Фактическое банковское состояние не изменено.</small>
        </div>}
      </section>}
    </main>
    <footer className="od-footer"><span>VADAROD · BLACKBOX</span><span>Финансовая платформа · Контроль доступа и операций</span></footer>
  </div>;
}

function BalancePanel({ overview }: { overview: Overview | null }) {
  return <section className="od-balance">
    <div className="od-overline">ДОСТУПНЫЙ ОСТАТОК</div>
    <div className="od-balance-value">{overview ? formatMoney(overview.balance, "").trim() : "—"}<small>{overview?.currency || "BYN"}</small></div>
    <div className="od-balance-foot"><span>Счёт ···· {overview?.client.account_suffix || "—"}</span><span>Основной счёт</span></div>
    <div className="od-balance-rule" />
    <div className="od-balance-pair"><span>Поступления за период</span><strong>{overview ? formatMoney(overview.metrics.inflows_month) : "—"}</strong></div>
    <div className="od-balance-pair"><span>Расходы за период</span><strong>{overview ? formatMoney(overview.metrics.outflows_month) : "—"}</strong></div>
  </section>;
}

function AgentData({
  data, onCreateDraft, onRejectDraft, paymentBusyId,
}: {
  data: Record<string, unknown>;
  onCreateDraft: (source: ApiTransaction) => void;
  onRejectDraft: (paymentId: string) => void;
  paymentBusyId: string | null;
}) {
  if (data.type === "what_if_simulation") {
    const assumptions = Array.isArray(data.assumptions) ? data.assumptions as string[] : [];
    const reserveStatus = String(data.reserve_status || "not_configured");
    return <div className="od-agent-data od-chat-whatif">
      <div className="od-data-heading">WHAT-IF · СЦЕНАРНАЯ ОЦЕНКА</div>
      <div className="od-preview-row"><span>Остаток до сценария</span><strong>{formatMoney(String(data.balance_before), String(data.currency || "BYN"))}</strong></div>
      <div className="od-preview-row"><span>Дополнительная трата</span><strong className="od-scenario-negative">−{formatMoney(String(data.additional_expense), String(data.currency || "BYN"))}</strong></div>
      <div className="od-preview-row"><span>Остаток после</span><strong>{formatMoney(String(data.balance_after_scenario), String(data.currency || "BYN"), true)}</strong></div>
      {data.reserve_amount !== null && data.reserve_amount !== undefined && <div className={`od-scenario-status od-scenario-status--${reserveStatus}`}>
        {reserveStatus === "below_reserve" ? "Остаток окажется ниже заданного резерва." : "Заданный резерв сохраняется."}
      </div>}
      {assumptions.map(item => <small className="od-data-note" key={item}>• {item}</small>)}
      <small className="od-data-note">Банковское состояние изменено: нет.</small>
    </div>;
  }
  if (data.type === "action_explanation") {
    const parameters = Array.isArray(data.parameters)
      ? data.parameters as Array<{ label: string; value: string }>
      : [];
    const steps = Array.isArray(data.steps)
      ? data.steps as Array<{ step: number; label: string; status: string; result: string }>
      : [];
    const sources = Array.isArray(data.sources) ? data.sources as string[] : [];
    return <div className="od-agent-data od-action-explanation">
      <div className="od-data-heading">РАЗБОР ПОСЛЕДНЕГО ДЕЙСТВИЯ</div>
      {data.available === false
        ? <small className="od-data-note">{String(data.summary || "История действий пока отсутствует.")}</small>
        : <>
          <div className="od-preview-row"><span>Намерение</span><strong>{String(data.intent_label || "—")}</strong></div>
          <div className="od-preview-row"><span>Статус</span><strong>{String(data.status_label || "—")}</strong></div>
          {parameters.length > 0 && <div className="od-explain-parameters">
            <small>ПАРАМЕТРЫ ОПЕРАЦИИ</small>
            {parameters.map(item => <div className="od-preview-row" key={item.label}><span>{item.label}</span><strong>{item.value}</strong></div>)}
          </div>}
          {steps.length > 0 && <div className="od-explain-steps">
            <small>ВЫПОЛНЕННЫЕ ШАГИ</small>
            {steps.map((step, index) => <div className="od-explain-step" key={`${step.step}-${index}`}>
              <span>{step.step}. {step.label}</span>
              <strong>{step.result}</strong>
            </div>)}
          </div>}
          <div className="od-explain-sources">
            <small>СВЯЗАННЫЕ ДОКУМЕНТЫ · {Number(data.source_count || 0)}</small>
            <strong>{sources.length ? sources.join(" · ") : "Документы не привязаны к этому действию"}</strong>
          </div>
          <small className="od-data-note">{String(data.safety_note || "")}</small>
        </>}
    </div>;
  }
  if (data.type === "financial_forecast") {
    return <div className="od-agent-data"><div className="od-data-grid">
      <div><small>ТЕКУЩИЙ ОСТАТОК</small><strong>{formatMoney(String(data.balance), String(data.currency || "BYN"))}</strong></div>
      <div><small>ПОСТУПЛЕНИЯ</small><strong className="od-data-positive">{formatMoney(String(data.known_inflows), String(data.currency || "BYN"))}</strong></div>
      <div><small>СПИСАНИЯ</small><strong>{formatMoney(String(data.known_outflows), String(data.currency || "BYN"))}</strong></div>
      <div><small>ПРОГНОЗНЫЙ ОСТАТОК</small><strong className="od-data-positive">{formatMoney(String(data.projected_balance), String(data.currency || "BYN"))}</strong></div>
    </div><small className="od-data-note">В расчёт включены документы с подтверждённым направлением движения средств.</small></div>;
  }
  if (data.type === "forecast_inputs") return <div className="od-agent-data"><strong>Расчёт остановлен безопасно</strong><small className="od-data-note">Входных подтверждённых признаков для расчёта недостаточно.</small></div>;
  if (data.type === "historical_run_rate_forecast") {
    const assumptions = Array.isArray(data.assumptions) ? data.assumptions as string[] : [];
    const ids = Array.isArray(data.source_document_ids) ? data.source_document_ids as string[] : [];
    return <div className="od-agent-data od-forecast-card">
      <div className="od-data-heading">ОЦЕНКА ОСТАТКА · ИСТОРИЧЕСКИЙ ТЕМП РАСХОДОВ</div>
      <div className="od-preview-row"><span>Текущий остаток · счёт ···· {String(data.account_suffix || "—")}</span><strong>{formatMoney(String(data.balance), String(data.currency || "BYN"))}</strong></div>
      <div className="od-preview-row"><span>Расходы за последние 30 дней</span><strong>{formatMoney(String(data.historical_outflow), String(data.currency || "BYN"))}</strong></div>
      <div className="od-preview-row"><span>Средний расход в день</span><strong>{formatMoney(String(data.average_daily_outflow), String(data.currency || "BYN"))}</strong></div>
      <div className="od-preview-row"><span>Оценка расходов на {String(data.horizon_days)} дн.</span><strong className="od-scenario-negative">−{formatMoney(String(data.projected_outflow), String(data.currency || "BYN"))}</strong></div>
      <div className="od-preview-row"><span>Расчётный остаток</span><strong>{formatMoney(String(data.projected_balance), String(data.currency || "BYN"), true)}</strong></div>
      <small className="od-data-note">Использовано исполненных документов: {Number(data.document_count || 0)} · {ids.join(", ")}</small>
      {assumptions.map(item => <small className="od-data-note" key={item}>• {item}</small>)}
      <small className="od-data-note">Расчёт не изменяет банковские данные.</small>
    </div>;
  }
  if (data.type === "payment_draft") {
    const payment = data.payment as ReviewPayment | undefined;
    const expiry = payment?.expires_at
      ? new Intl.DateTimeFormat("ru-RU", { dateStyle: "short", timeStyle: "short" }).format(new Date(payment.expires_at))
      : "не указан";
    const pending = payment?.status === "pending_confirmation";
    return <div className="od-agent-data od-payment-preview">
      <div className="od-data-heading">ЧЕРНОВИК СОХРАНЁН · ПРОВЕРКА РЕКВИЗИТОВ</div>
      <div className="od-preview-row"><span>Получатель</span><strong>{payment?.counterparty_name || "—"}</strong></div>
      <div className="od-preview-row"><span>Сумма</span><strong>{payment?.amount ? formatMoney(payment.amount, payment.currency || "BYN") : "—"}</strong></div>
      <div className="od-preview-row"><span>Счёт списания</span><strong>{payment?.payer_account_masked || "—"}</strong></div>
      <div className="od-preview-row"><span>Счёт получателя</span><strong>{payment?.counterparty_account_masked || "—"}</strong></div>
      <div className="od-preview-row"><span>Назначение</span><strong>{payment?.purpose || "—"}</strong></div>
      <div className="od-preview-row"><span>Исходный документ</span><strong>{payment?.source_document_id || "—"}</strong></div>
      <div className="od-preview-row"><span>Состояние</span><strong>{pending ? "Ожидает решения пользователя" : payment?.status || "не определено"}</strong></div>
      <div className="od-preview-row"><span>Срок проверки</span><strong>{expiry}</strong></div>
      <small className="od-data-note">Fingerprint версии: {payment?.review_fingerprint ? payment.review_fingerprint.slice(0, 24) + "…" : "не сформирован"}.</small>
      <small className="od-data-note">Это внутренний черновик для проверки. Он не создан в банковском API, не подписан и не отправлен. Подтверждение и отправка отключены.</small>
      {pending && payment?.id && <div className="od-payment-actions">
        <button className="od-payment-reject" disabled={paymentBusyId === payment.id} onClick={() => onRejectDraft(payment.id)}>
          {paymentBusyId === payment.id ? "Обрабатываю…" : "Отклонить черновик"}
        </button>
      </div>}
    </div>;
  }
  if (data.type === "payment_draft_preview") {
    const source = data.source_document as ApiTransaction | undefined;
    return <div className="od-agent-data od-payment-preview">
      <div className="od-data-heading">ПРЕДЛОЖЕНИЕ ПОВТОРНОГО ПЛАТЕЖА</div>
      <div className="od-preview-row"><span>Получатель</span><strong>{source?.counterparty_name || "—"}</strong></div>
      <div className="od-preview-row"><span>Сумма</span><strong>{source ? formatMoney(String(source.amount), source.currency || "BYN") : "—"}</strong></div>
      <div className="od-preview-row"><span>Назначение</span><strong>{source?.purpose || "—"}</strong></div>
      <div className="od-preview-row"><span>Исходный документ</span><strong>{source?.id || "—"}</strong></div>
      <div className="od-preview-row"><span>Дата документа</span><strong>{source?.date ? source.date.split("-").reverse().join(".") : "—"}</strong></div>
      <small className="od-data-note">Перед сохранением Backend повторно проверит исполненный статус, получателя и счёт списания.</small>
      {source?.id && <div className="od-payment-actions">
        <button className="od-payment-create" disabled={paymentBusyId === source.id} onClick={() => onCreateDraft(source)}>
          {paymentBusyId === source.id ? "Проверяю реквизиты…" : "Создать черновик для проверки"}
        </button>
      </div>}
    </div>;
  }
  if (data.type === "transactions" && Array.isArray(data.transactions)) {
    const rows = data.transactions as ApiTransaction[];
    if (rows.length === 0) {
      return <div className="od-agent-data od-empty-results">
        <strong>Совпадений не найдено</strong>
        <small>Проверьте название контрагента, расширьте диапазон дат или уберите дополнительный фильтр. Никакие документы не были изменены.</small>
      </div>;
    }
    return <div className="od-agent-data od-inline-results">
      {rows.slice(0, 5).map((item, index) =>
        <div className="od-inline-result od-inline-result--detailed" key={String(item.id || index)}>
          <div className="od-inline-result-copy">
            <strong>{item.counterparty_name || "Контрагент не указан"}</strong>
            <small>Документ #{item.id || "—"} · {item.date ? item.date.split("-").reverse().join(".") : "Дата не указана"}</small>
            <small>{item.purpose || "Назначение не указано"}</small>
            <small>Статус: {item.status?.name || "не указан"}</small>
          </div>
          <strong className="od-inline-result-amount">{item.direction ? formatMoney(item.direction === "outflow" ? -Number(item.amount) : Number(item.amount), item.currency || "BYN", true) : formatMoney(String(item.amount || "0"), item.currency || "BYN")}</strong>
        </div>)}
      {rows.length > 5 && <small className="od-data-note">И ещё {rows.length - 5} записей в журнале операций.</small>}
      <small className="od-data-note">Показаны дата, сумма, назначение, статус и номер документа.</small>
    </div>;
  }
  if (data.type === "transaction" && data.transaction) {
    const item = data.transaction as ApiTransaction;
    return <div className="od-agent-data od-transaction-detail">
      <div className="od-preview-row"><span>Контрагент</span><strong>{item.counterparty_name || "—"}</strong></div>
      <div className="od-preview-row"><span>Сумма</span><strong>{formatMoney(String(item.amount || "0"), item.currency || "BYN")}</strong></div>
      <div className="od-preview-row"><span>Дата</span><strong>{item.date ? item.date.split("-").reverse().join(".") : "—"}</strong></div>
      <div className="od-preview-row"><span>Документ</span><strong>{item.id || "—"}</strong></div>
      <div className="od-preview-row"><span>Статус</span><strong>{item.status?.name || "—"}</strong></div>
      <small className="od-data-note">Назначение: {item.purpose || "не указано"}</small>
    </div>;
  }
  return null;
}

function TransactionList({ rows }: { rows: Transaction[] }) {
  if (!rows.length) return <div className="od-empty">Нет операций для отображения. Запросите данные через BLACKBOX.</div>;
  return <div className="od-table-wrap"><table className="od-table">
    <thead><tr><th>ДАТА</th><th>КОНТРАГЕНТ</th><th>НАЗНАЧЕНИЕ</th><th>СУММА</th><th>СТАТУС</th></tr></thead>
    <tbody>{rows.map(row => <tr key={row.id}>
      <td className="od-date-cell">{row.date}</td>
      <td className="od-party">{row.party}<small>{row.ref}</small></td>
      <td className="od-note-cell">{row.note}</td>
      <td className={`od-amount ${row.amount > 0 ? "od-in" : ""}`}>{formatMoney(row.amount, "BYN", row.direction !== undefined)}</td>
      <td><span className="od-state">{row.status}</span></td>
    </tr>)}</tbody>
  </table></div>;
}

function AnalyticsView({ overview }: { overview: Overview | null }) {
  const rows = overview?.transactions.map(mapTransaction) ?? [];
  const completedTotal = rows.reduce((sum, item) => sum + Math.abs(item.amount), 0);
  return <div className="od-analytics-view">
    <div className="od-metric-grid">
      <section className="od-metric-card"><span className="od-overline">ПОСТУПЛЕНИЯ</span><strong>—</strong><span className="od-metric-muted">Нет подтверждённых данных</span></section>
      <section className="od-metric-card"><span className="od-overline">ИСПОЛНЕННЫЕ ПЛАТЕЖИ</span><strong>{formatMoney(completedTotal)}</strong><span className="od-metric-change">По исполненным документам</span></section>
      <section className="od-metric-card"><span className="od-overline">ПЛАНОВЫЕ ДОКУМЕНТЫ</span><strong>{overview?.metrics.planned_documents ?? "—"}</strong><span className="od-metric-muted">Активные документы</span></section>
    </div>
    <section className="od-ledger od-chart-panel">
      <div className="od-section-head"><div><span className="od-overline">ИСТОРИЯ ОПЕРАЦИЙ</span><h2>История платёжных документов</h2></div><span className="od-view-tag">{rows.length} документов</span></div>
      <TransactionList rows={rows} />
      <p className="od-chart-footnote">В текущем периоде доступны исполненные платёжные поручения. Прогноз денежных потоков строится только при наличии подтверждённых поступлений и плановых обязательств.</p>
    </section>
  </div>;
}

export default App;
