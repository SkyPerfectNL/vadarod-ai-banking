import { useMemo, useState } from "react";

type Page = "overview" | "workspace" | "transactions" | "payments" | "insights";
type IconName = "grid" | "sparkles" | "arrow-left-right" | "credit-card" | "chart" | "search" | "bell" | "chevron-down" | "arrow-up-right" | "arrow-down-left" | "wallet" | "calendar" | "filter" | "plus" | "send" | "paperclip" | "clock" | "check" | "x" | "more" | "download" | "external" | "shield" | "message" | "file" | "trend" | "menu" | "info";

const iconPaths: Record<IconName, React.ReactNode> = {
  grid: <><rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/></>,
  sparkles: <><path d="m12 3 1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8L12 3Z"/><path d="m19 14 .9 2.1L22 17l-2.1.9L19 20l-.9-2.1L16 17l2.1-.9L19 14Z"/></>,
  "arrow-left-right": <><path d="M17 3l4 4-4 4"/><path d="M3 7h18"/><path d="m7 21-4-4 4-4"/><path d="M21 17H3"/></>,
  "credit-card": <><rect x="2.5" y="4.5" width="19" height="15" rx="2.5"/><path d="M2.5 9.5h19M7 15h3"/></>,
  chart: <><path d="M3 3v18h18"/><path d="m7 14 4-4 3 3 6-7"/></>,
  search: <><circle cx="10.8" cy="10.8" r="6.8"/><path d="m16 16 5 5"/></>,
  bell: <><path d="M18 8a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9"/><path d="M10 21h4"/></>,
  "chevron-down": <path d="m6 9 6 6 6-6"/>,
  "arrow-up-right": <><path d="M7 17 17 7M7 7h10v10"/></>,
  "arrow-down-left": <><path d="M17 7 7 17M17 17H7V7"/></>,
  wallet: <><rect x="3" y="5" width="18" height="15" rx="2.5"/><path d="M3 8h18M16 14h2"/></>,
  calendar: <><rect x="3" y="5" width="18" height="16" rx="2"/><path d="M7 3v4m10-4v4M3 10h18"/></>,
  filter: <><path d="M4 6h16M7 12h10m-7 6h4"/></>,
  plus: <><path d="M12 5v14M5 12h14"/></>,
  send: <><path d="m22 2-7 20-4-9-9-4Z"/><path d="M22 2 11 13"/></>,
  paperclip: <path d="m8 12.5 7.1-7.1a4 4 0 0 1 5.7 5.7l-9.2 9.2a6 6 0 0 1-8.5-8.5l9.2-9.2"/>,
  clock: <><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></>,
  check: <path d="m5 12 4 4L19 6"/>,
  x: <><path d="m18 6-12 12M6 6l12 12"/></>,
  more: <><circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/></>,
  download: <><path d="M12 3v12m-5-5 5 5 5-5"/><path d="M5 19h14"/></>,
  external: <><path d="M14 3h7v7m0-7L10 14"/><path d="M19 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2h6"/></>,
  shield: <><path d="M12 22s8-4 8-11V5l-8-3-8 3v6c0 7 8 11 8 11Z"/><path d="m9 12 2 2 4-4"/></>,
  message: <><path d="M21 11.5a8.4 8.4 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.4 8.4 0 0 1-3.8-.9L3 21l1.9-5.7a8.4 8.4 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.4 8.4 0 0 1 3.8-.9h.5a8.5 8.5 0 0 1 8 8v.5Z"/></>,
  file: <><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8Z"/><path d="M14 2v6h6M8 13h8m-8 4h8"/></>,
  trend: <><path d="m3 17 6-6 4 4 8-9"/><path d="M15 6h6v6"/></>,
  menu: <><path d="M4 6h16M4 12h16M4 18h16"/></>,
  info: <><circle cx="12" cy="12" r="9"/><path d="M12 11v5m0-8h.01"/></>
};

function Icon({ name, size = 18 }: { name: IconName; size?: number }) {
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{iconPaths[name]}</svg>;
}

const navItems: { id: Page; label: string; icon: IconName }[] = [
  { id: "overview", label: "Обзор", icon: "grid" },
  { id: "workspace", label: "AI Workspace", icon: "sparkles" },
  { id: "transactions", label: "Операции", icon: "arrow-left-right" },
  { id: "payments", label: "Платежи", icon: "credit-card" },
  { id: "insights", label: "Аналитика", icon: "chart" }
];

const transactions = [
  { id: "TRX-02841", name: "ООО «Северный поток»", detail: "Оплата поставки оборудования", date: "Сегодня, 11:42", amount: "− 4 850,00", currency: "BYN", status: "Исполнено", kind: "out", initials: "СП", tone: "blue" },
  { id: "TRX-02840", name: "ИП Ковалёв А.А.", detail: "Оплата по счёту № 184", date: "Сегодня, 09:18", amount: "+ 12 400,00", currency: "BYN", status: "Зачислено", kind: "in", initials: "К", tone: "mint" },
  { id: "TRX-02839", name: "ООО «ТехноСнаб»", detail: "Комплектующие и материалы", date: "Вчера, 16:05", amount: "− 1 280,50", currency: "BYN", status: "Исполнено", kind: "out", initials: "ТС", tone: "violet" },
  { id: "TRX-02838", name: "Белтелеком", detail: "Услуги связи · договор 0091", date: "Вчера, 12:31", amount: "− 96,00", currency: "BYN", status: "Исполнено", kind: "out", initials: "Б", tone: "amber" },
  { id: "TRX-02837", name: "ООО «ГринМаркет»", detail: "Возврат по договору поставки", date: "28 ноя, 15:22", amount: "+ 620,00", currency: "BYN", status: "Зачислено", kind: "in", initials: "ГМ", tone: "green" },
  { id: "TRX-02836", name: "Аренда офиса", detail: "Арендная плата за декабрь", date: "28 ноя, 10:04", amount: "− 1 500,00", currency: "BYN", status: "Исполнено", kind: "out", initials: "А", tone: "slate" }
];

const money = (value: string) => value;
const pageTitles: Record<Page, { title: string; subtitle: string }> = {
  overview: { title: "Обзор", subtitle: "Финансовая картина вашего бизнеса" },
  workspace: { title: "AI Workspace", subtitle: "Банковские задачи в одном рабочем пространстве" },
  transactions: { title: "Операции", subtitle: "История движения средств по счетам" },
  payments: { title: "Платежи", subtitle: "Черновики и история платёжных документов" },
  insights: { title: "Аналитика", subtitle: "Денежные потоки и прогноз на основе известных операций" }
};

function Badge({ children, tone = "neutral" }: { children: React.ReactNode; tone?: "neutral" | "success" | "warning" | "danger" | "info" }) {
  return <span className={`badge badge--${tone}`}><span className="badge__dot" />{children}</span>;
}

function Button({ children, variant = "secondary", onClick, disabled = false, className = "" }: { children: React.ReactNode; variant?: "primary" | "secondary" | "ghost" | "danger"; onClick?: () => void; disabled?: boolean; className?: string }) {
  return <button type="button" className={`button button--${variant} ${className}`} onClick={onClick} disabled={disabled}>{children}</button>;
}

function PanelTitle({ title, action }: { title: string; action?: React.ReactNode }) {
  return <div className="panel-title"><h2>{title}</h2>{action}</div>;
}

function Sidebar({ active, onNavigate, open, onClose }: { active: Page; onNavigate: (page: Page) => void; open: boolean; onClose: () => void }) {
  return <>
    {open && <button className="sidebar-backdrop" aria-label="Закрыть меню" onClick={onClose} />}
    <aside className={`sidebar ${open ? "sidebar--open" : ""}`}>
      <div className="brand"><div className="brand-mark">V<span>.</span></div><div><strong>VADAROD</strong><small>BUSINESS BANKING</small></div></div>
      <div className="workspace-switch"><div className="company-avatar">N</div><div className="workspace-switch__text"><strong>Northstar Studio</strong><span>Бизнес-аккаунт</span></div><Icon name="chevron-down" size={15}/></div>
      <div className="nav-caption">РАБОЧЕЕ ПРОСТРАНСТВО</div>
      <nav className="nav-list" aria-label="Основная навигация">
        {navItems.map(item => <button key={item.id} className={`nav-item ${active === item.id ? "nav-item--active" : ""}`} onClick={() => { onNavigate(item.id); onClose(); }}><Icon name={item.icon}/><span>{item.label}</span>{item.id === "payments" && <i className="nav-count">1</i>}</button>)}
      </nav>
      <div className="sidebar-bottom">
        <div className="sidebar-help"><div className="help-icon"><Icon name="shield" size={17}/></div><div><strong>Демо-среда</strong><span>Только синтетические данные</span></div></div>
        <div className="sidebar-user"><div className="user-avatar">АК</div><div className="sidebar-user__text"><strong>Алексей К.</strong><span>Владелец бизнеса</span></div><Icon name="more" size={18}/></div>
      </div>
    </aside>
  </>;
}

function Topbar({ onMenu }: { onMenu: () => void }) {
  return <header className="topbar">
    <div className="topbar-mobile"><button className="icon-button" onClick={onMenu} aria-label="Открыть меню"><Icon name="menu"/></button><span className="mobile-brand">VADAROD</span></div>
    <div className="breadcrumb"><span>Рабочее пространство</span><span className="breadcrumb-separator">/</span><strong>Northstar Studio</strong></div>
    <div className="topbar-actions"><div className="demo-pill"><span/> DEMO ENVIRONMENT</div><button className="icon-button notification-button" aria-label="Уведомления"><Icon name="bell"/><i/></button><div className="topbar-divider"/><div className="topbar-profile"><div className="user-avatar user-avatar--small">АК</div><span>Алексей К.</span><Icon name="chevron-down" size={14}/></div></div>
  </header>;
}

function Composer({ value, onChange, onSubmit, placeholder = "Например: найди последний платёж поставщику", compact = false }: { value: string; onChange: (value: string) => void; onSubmit: () => void; placeholder?: string; compact?: boolean }) {
  return <form className={`composer ${compact ? "composer--compact" : ""}`} onSubmit={event => { event.preventDefault(); onSubmit(); }}>
    <textarea aria-label="Сообщение AI-ассистенту" value={value} onChange={event => onChange(event.target.value)} placeholder={placeholder} rows={compact ? 2 : 3} onKeyDown={event => { if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); onSubmit(); } }}/>
    <div className="composer-footer"><span className="composer-hint"><Icon name="sparkles" size={14}/> AI-помощник · демо-режим</span><div className="composer-actions"><button type="button" className="icon-button composer-attach" aria-label="Прикрепить файл" title="В демо-версии недоступно"><Icon name="paperclip" size={17}/></button><button type="submit" className="send-button" disabled={!value.trim()}><span>Отправить</span><Icon name="send" size={15}/></button></div></div>
  </form>;
}

function Overview({ onNavigate, onOpenTransaction, onOpenPayment }: { onNavigate: (page: Page) => void; onOpenTransaction: (id: string) => void; onOpenPayment: () => void }) {
  const [prompt, setPrompt] = useState("");
  const prompts = ["Найди последний платёж поставщику", "Подготовь повторный платёж", "Спрогнозируй остаток на месяц"];
  return <div className="page-stack">
    <div className="welcome-row"><div><div className="eyebrow">ПОНЕДЕЛЬНИК, 1 ДЕКАБРЯ 2026</div><h1>Добрый день, Алексей</h1><p>Вот что происходит с финансами Northstar Studio.</p></div><Button onClick={() => onNavigate("workspace")} variant="secondary"><Icon name="sparkles" size={16}/> Открыть AI Workspace</Button></div>
    <div className="metrics-grid">
      <section className="metric-card metric-card--balance"><div className="metric-top"><span>Доступный баланс</span><span className="metric-icon"><Icon name="wallet"/></span></div><div className="metric-value">128 450<span>,80</span><small>BYN</small></div><div className="metric-foot"><span className="metric-change"><Icon name="trend" size={14}/> +8,4%</span><span>к предыдущему месяцу</span></div><div className="balance-decoration"/></section>
      <section className="metric-card"><div className="metric-top"><span>Поступления за месяц</span><span className="metric-icon metric-icon--mint"><Icon name="arrow-down-left"/></span></div><div className="metric-value">42 800<span>,00</span><small>BYN</small></div><div className="metric-foot"><span className="metric-change"><Icon name="trend" size={14}/> +12,6%</span><span>к ноябрю</span></div></section>
      <section className="metric-card"><div className="metric-top"><span>Расходы за месяц</span><span className="metric-icon metric-icon--amber"><Icon name="arrow-up-right"/></span></div><div className="metric-value">18 240<span>,50</span><small>BYN</small></div><div className="metric-foot"><span className="metric-neutral">−3,2%</span><span>к ноябрю</span></div></section>
      <section className="metric-card"><div className="metric-top"><span>Ожидают внимания</span><span className="metric-icon metric-icon--amber"><Icon name="clock"/></span></div><div className="metric-value">1<small>действие</small></div><div className="metric-foot"><button className="text-link" onClick={onOpenPayment}>Посмотреть черновик <Icon name="arrow-up-right" size={13}/></button></div></section>
    </div>
    <div className="overview-grid">
      <div className="main-column">
        <section className="panel ai-entry-panel"><div className="ai-entry-heading"><div className="ai-orb"><Icon name="sparkles" size={20}/></div><div><h2>Чем могу помочь?</h2><p>Опишите задачу обычным языком. Я подготовлю данные и покажу результат.</p></div><Badge tone="success">Готов к работе</Badge></div><Composer value={prompt} onChange={setPrompt} onSubmit={() => { if (prompt.trim()) onNavigate("workspace"); }}/><div className="suggestion-row">{prompts.map(item => <button key={item} onClick={() => { setPrompt(item); onNavigate("workspace"); }}>{item}<Icon name="arrow-up-right" size={13}/></button>)}</div></section>
        <section className="panel activity-panel"><PanelTitle title="Движение средств" action={<button className="select-button">Последние 30 дней <Icon name="chevron-down" size={14}/></button>}/><div className="chart-legend"><span><i className="legend-dot legend-dot--mint"/>Поступления</span><span><i className="legend-dot legend-dot--blue"/>Расходы</span></div><div className="chart-area"><div className="chart-y-labels"><span>20k</span><span>15k</span><span>10k</span><span>5k</span><span>0</span></div><svg className="overview-chart" viewBox="0 0 680 190" preserveAspectRatio="none" role="img" aria-label="Демонстрационный график поступлений и расходов за последние недели"><defs><linearGradient id="mintFill" x1="0" x2="0" y1="0" y2="1"><stop offset="0%" stopColor="#A7E6C2" stopOpacity=".22"/><stop offset="100%" stopColor="#A7E6C2" stopOpacity="0"/></linearGradient></defs>{[12,52,92,132,172].map(y=><line key={y} x1="0" x2="680" y1={y} y2={y} stroke="#263747" strokeDasharray="3 5"/>)}<path d="M0 126 C45 112 56 94 105 102 S160 132 210 88 S275 105 315 76 S370 96 420 63 S480 84 525 50 S610 66 680 28 L680 172 L0 172Z" fill="url(#mintFill)"/><path d="M0 126 C45 112 56 94 105 102 S160 132 210 88 S275 105 315 76 S370 96 420 63 S480 84 525 50 S610 66 680 28" fill="none" stroke="#A7E6C2" strokeWidth="2.5" vectorEffect="non-scaling-stroke"/><path d="M0 150 C48 140 64 148 105 132 S166 146 210 125 S270 139 315 117 S370 130 420 108 S475 124 525 102 S610 117 680 89" fill="none" stroke="#8CBCEB" strokeWidth="2" strokeDasharray="5 4" vectorEffect="non-scaling-stroke"/></svg></div><div className="chart-x-labels"><span>3 ноя</span><span>10 ноя</span><span>17 ноя</span><span>24 ноя</span><span>1 дек</span></div><div className="chart-note">Демонстрационная визуализация · значения не получены из банковского API</div></section>
        <section className="panel transactions-panel"><PanelTitle title="Последние операции" action={<button className="text-link" onClick={() => onNavigate("transactions")}>Все операции <Icon name="arrow-up-right" size={14}/></button>}/><TransactionTable rows={transactions.slice(0, 4)} onSelect={onOpenTransaction}/></section>
      </div>
      <aside className="side-column">
        <section className="panel accounts-panel"><PanelTitle title="Счета" action={<button className="icon-button small-icon" aria-label="Дополнительные действия"><Icon name="more"/></button>}/><div className="account-item"><div className="account-symbol account-symbol--mint"><Icon name="wallet"/></div><div className="account-info"><strong>Расчётный счёт</strong><span>BYN ···· 4821</span></div><div className="account-balance">96 200,80 <small>BYN</small></div></div><div className="account-item"><div className="account-symbol account-symbol--blue"><Icon name="wallet"/></div><div className="account-info"><strong>Валютный счёт</strong><span>USD ···· 1904</span></div><div className="account-balance">10 250,00 <small>USD</small></div></div><div className="account-item"><div className="account-symbol account-symbol--amber"><Icon name="wallet"/></div><div className="account-info"><strong>Накопительный</strong><span>BYN ···· 7712</span></div><div className="account-balance">32 250,00 <small>BYN</small></div></div><div className="fixture-label"><span/>Демонстрационные данные</div></section>
        <section className="panel pending-panel"><div className="pending-heading"><div className="pending-icon"><Icon name="file"/></div><Badge tone="warning">Ожидает проверки</Badge></div><div className="pending-kicker">ЧЕРНОВИК ПЛАТЕЖА</div><h3>ООО «Северный поток»</h3><div className="pending-amount">4 850,00 <small>BYN</small></div><p>Оплата поставки оборудования</p><div className="pending-meta"><span><Icon name="calendar" size={14}/> Сегодня, 12:10</span><span><Icon name="clock" size={14}/> До 18:00</span></div><Button variant="primary" className="button-full" onClick={onOpenPayment}>Проверить платёж <Icon name="arrow-up-right" size={15}/></Button><div className="pending-disclaimer">Платёж не отправлен. Требуется отдельное подтверждение.</div></section>
        <section className="trust-note"><Icon name="shield" size={17}/><p><strong>Контроль остаётся за вами.</strong><br/>AI готовит действия, но не подтверждает платежи самостоятельно.</p></section>
      </aside>
    </div>
  </div>;
}

function TransactionTable({ rows, onSelect }: { rows: typeof transactions; onSelect: (id: string) => void }) {
  return <div className="table-wrap"><table className="data-table"><thead><tr><th>КОНТРАГЕНТ</th><th>ДАТА</th><th>СУММА</th><th>СТАТУС</th><th/></tr></thead><tbody>{rows.map(row => <tr key={row.id} onClick={() => onSelect(row.id)} tabIndex={0} onKeyDown={event => { if (event.key === "Enter") onSelect(row.id); }}><td><div className="transaction-party"><div className={`party-avatar party-avatar--${row.tone}`}>{row.initials}</div><div><strong>{row.name}</strong><span>{row.detail}</span></div></div></td><td className="date-cell">{row.date}</td><td className={`amount-cell amount-cell--${row.kind}`}>{money(row.amount)} <small>{row.currency}</small></td><td><Badge tone={row.kind === "in" ? "success" : "neutral"}>{row.status}</Badge></td><td><button className="row-more" aria-label="Открыть операцию"><Icon name="arrow-up-right" size={15}/></button></td></tr>)}</tbody></table></div>;
}

function Workspace({ onPayment }: { onPayment: () => void }) {
  const [input, setInput] = useState("");
  const [messages, setMessages] = useState<{ role: "user" | "assistant"; text: string; kind?: "transaction" | "payment" }[]>([
    { role: "assistant", text: "Добрый день! Я помогу найти операции, подготовить платёжный документ или разобраться в движении средств. Все данные в этой версии демонстрационные." },
    { role: "user", text: "Найди последний платёж поставщику Северный поток." },
    { role: "assistant", text: "Нашёл подходящую операцию в демонстрационном наборе. Ниже основные сведения, на которых основан результат.", kind: "transaction" }
  ]);
  const send = () => {
    const text = input.trim();
    if (!text) return;
    setMessages(current => [...current, { role: "user", text }, { role: "assistant", text: "Запрос принят в демонстрационном режиме. Для выполнения реального поиска необходимо подключение Backend и утверждённого банковского API. Сейчас я не отправляю запросы и не выполняю банковские действия." }]);
    setInput("");
  };
  return <div className="workspace-layout">
    <section className="panel conversation-panel"><div className="conversation-header"><div><div className="eyebrow">СЕССИЯ · DEMO-SESSION-001</div><h2>Банковский помощник</h2></div><Badge tone="success">Демо-режим</Badge></div><div className="conversation-body">{messages.map((message, index) => <div key={index} className={`message-row message-row--${message.role}`}><div className={`message-avatar ${message.role === "assistant" ? "message-avatar--ai" : ""}`}>{message.role === "assistant" ? <Icon name="sparkles" size={16}/> : "АК"}</div><div className="message-content"><div className="message-meta">{message.role === "assistant" ? "VADAROD ASSISTANT" : "ВЫ"} <span>{message.role === "assistant" ? "12:04" : "12:03"}</span></div><div className="message-bubble">{message.text}</div>{message.kind === "transaction" && <div className="result-card"><div className="result-card-top"><span className="result-type"><Icon name="file" size={14}/> НАЙДЕННАЯ ОПЕРАЦИЯ</span><Badge tone="success">Исполнено</Badge></div><h3>ООО «Северный поток»</h3><p>Оплата поставки оборудования</p><div className="result-amount">4 850,00 <small>BYN</small></div><div className="result-grid"><div><span>Дата операции</span><strong>01.12.2026 · 11:42</strong></div><div><span>Источник</span><strong>Демо-набор операций</strong></div><div><span>Идентификатор</span><strong>TRX-02841</strong></div><div><span>Счёт</span><strong>•••• 4821</strong></div></div><div className="result-source"><Icon name="shield" size={14}/> Значения приведены для демонстрации интерфейса</div></div>}</div></div>)}</div><div className="conversation-compose"><Composer value={input} onChange={setInput} onSubmit={send} placeholder="Напишите, что нужно сделать..." compact/><div className="compose-footnote">Enter — отправить · Shift + Enter — новая строка</div></div></section>
    <aside className="workspace-context"><section className="panel context-panel"><PanelTitle title="Контекст сессии"/><div className="context-item"><span className="context-icon"><Icon name="wallet"/></span><div><strong>Northstar Studio</strong><small>Активный клиент</small></div></div><div className="context-item"><span className="context-icon"><Icon name="calendar"/></span><div><strong>1 декабря 2026</strong><small>Период сессии</small></div></div><div className="context-item"><span className="context-icon"><Icon name="shield"/></span><div><strong>Только чтение</strong><small>Без реальных операций</small></div></div></section><section className="panel quick-actions"><PanelTitle title="Быстрые сценарии"/><button onClick={() => setInput("Найди последний платёж поставщику")}><Icon name="search"/>Найти операцию<Icon name="arrow-up-right" size={14}/></button><button onClick={() => { onPayment(); }}><Icon name="file"/>Проверить черновик платежа<Icon name="arrow-up-right" size={14}/></button><button onClick={() => setInput("Спрогнозируй остаток на конец месяца")}><Icon name="chart"/>Финансовый прогноз<Icon name="arrow-up-right" size={14}/></button></section><div className="context-disclaimer"><Icon name="shield" size={16}/><span>Ассистент не может самостоятельно подтвердить, подписать или отправить платёж.</span></div></aside>
  </div>;
}

function Transactions({ onSelect }: { onSelect: (id: string) => void }) {
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState("all");
  const filtered = useMemo(() => transactions.filter(item => (filter === "all" || item.kind === filter) && (item.name + item.detail + item.id).toLowerCase().includes(query.toLowerCase())), [query, filter]);
  return <div className="page-stack"><div className="welcome-row"><div><div className="eyebrow">ФИНАНСОВЫЕ ДАННЫЕ</div><h1>Операции</h1><p>Все движения средств в одном списке.</p></div><Button variant="secondary" onClick={() => window.alert("Экспорт будет доступен после подключения Backend.")}><Icon name="download" size={16}/> Экспорт</Button></div><div className="transaction-summary"><div><span>Всего операций</span><strong>128</strong></div><div><span>Поступления</span><strong className="positive">42 800,00 BYN</strong></div><div><span>Расходы</span><strong>18 240,50 BYN</strong></div><div><span>Период</span><strong>Ноябрь — декабрь 2026</strong></div></div><section className="panel full-table-panel"><div className="table-toolbar"><div className="search-field"><Icon name="search" size={17}/><input aria-label="Поиск операций" placeholder="Поиск по контрагенту или назначению" value={query} onChange={event => setQuery(event.target.value)}/></div><div className="filter-group"><button className={filter === "all" ? "filter-chip filter-chip--active" : "filter-chip"} onClick={() => setFilter("all")}>Все</button><button className={filter === "in" ? "filter-chip filter-chip--active" : "filter-chip"} onClick={() => setFilter("in")}>Поступления</button><button className={filter === "out" ? "filter-chip filter-chip--active" : "filter-chip"} onClick={() => setFilter("out")}>Расходы</button><button className="filter-button"><Icon name="filter" size={15}/> Фильтры</button></div></div><TransactionTable rows={filtered} onSelect={onSelect}/>{filtered.length === 0 && <div className="empty-state"><Icon name="search" size={24}/><strong>Ничего не найдено</strong><span>Измените поисковый запрос или фильтр.</span></div>}<div className="table-pagination"><span>Показано {filtered.length} из 128 демонстрационных операций</span><div><button disabled>Назад</button><button className="page-current">1</button><button>2</button><button>3</button><button>Вперёд</button></div></div></section><div className="fixture-banner"><Icon name="shield" size={16}/> Все записи на этой странице — синтетические демонстрационные данные. Они не являются выпиской из реального банковского счёта.</div></div>;
}

function Payments({ onOpenReview }: { onOpenReview: () => void }) {
  const [tab, setTab] = useState("all");
  return <div className="page-stack"><div className="welcome-row"><div><div className="eyebrow">ПЛАТЁЖНЫЕ ДОКУМЕНТЫ</div><h1>Платежи</h1><p>Проверяйте детали и контролируйте каждый шаг.</p></div><Button variant="primary" onClick={() => window.alert("Создание платёжного черновика станет доступно после подключения AI и Backend.")}><Icon name="plus" size={16}/> Новый платёж</Button></div><div className="payment-alert"><div className="payment-alert-icon"><Icon name="clock" size={18}/></div><div><strong>Один платёж ожидает проверки</strong><span>Черновик подготовлен, но ещё не отправлен. Проверьте реквизиты перед подтверждением.</span></div><Button onClick={onOpenReview}>Открыть черновик <Icon name="arrow-up-right" size={14}/></Button></div><section className="panel payments-panel"><div className="payment-tabs">{[{id:"all",label:"Все платежи"},{id:"pending",label:"Ожидают подтверждения"},{id:"done",label:"Завершённые"}].map(item => <button key={item.id} className={tab === item.id ? "payment-tab payment-tab--active" : "payment-tab"} onClick={() => setTab(item.id)}>{item.label}{item.id === "pending" && <i>1</i>}</button>)}</div>{(tab === "all" || tab === "pending") && <button className="payment-row payment-row--pending" onClick={onOpenReview}><div className="payment-doc-icon"><Icon name="file"/></div><div className="payment-row-main"><strong>ООО «Северный поток»</strong><span>Оплата поставки оборудования · PAY-DEMO-001</span></div><div className="payment-row-amount">4 850,00 <small>BYN</small></div><Badge tone="warning">Ожидает проверки</Badge><Icon name="arrow-up-right" size={16}/></button>}{(tab === "all" || tab === "done") && <><div className="payment-row"><div className="payment-doc-icon payment-doc-icon--muted"><Icon name="file"/></div><div className="payment-row-main"><strong>ООО «ТехноСнаб»</strong><span>Комплектующие и материалы · PAY-DEMO-002</span></div><div className="payment-row-amount">1 280,50 <small>BYN</small></div><Badge tone="success">Исполнено в демо</Badge><Icon name="arrow-up-right" size={16}/></div><div className="payment-row"><div className="payment-doc-icon payment-doc-icon--muted"><Icon name="file"/></div><div className="payment-row-main"><strong>Белтелеком</strong><span>Услуги связи · PAY-DEMO-003</span></div><div className="payment-row-amount">96,00 <small>BYN</small></div><Badge tone="success">Исполнено в демо</Badge><Icon name="arrow-up-right" size={16}/></div></>}</section><div className="payment-safety"><Icon name="shield" size={18}/><div><strong>Подтверждение всегда остаётся отдельным действием</strong><p>Сообщение AI-ассистенту не может подтвердить платёж. Перед подтверждением пользователь должен увидеть все реквизиты и явно согласиться с действием.</p></div></div></div>;
}

function Insights() {
  const [period, setPeriod] = useState("30");
  return <div className="page-stack"><div className="welcome-row"><div><div className="eyebrow">ФИНАНСОВАЯ КАРТИНА</div><h1>Аналитика</h1><p>Понимайте динамику и планируйте следующие шаги.</p></div><div className="period-switch">{[{id:"30",label:"30 дней"},{id:"90",label:"90 дней"}].map(item => <button key={item.id} className={period === item.id ? "period-active" : ""} onClick={() => setPeriod(item.id)}>{item.label}</button>)}</div></div><div className="insight-metrics"><div className="panel insight-metric"><span>Поступления</span><strong>42 800,00 <small>BYN</small></strong><Badge tone="success">+12,6%</Badge></div><div className="panel insight-metric"><span>Расходы</span><strong>18 240,50 <small>BYN</small></strong><Badge tone="neutral">−3,2%</Badge></div><div className="panel insight-metric"><span>Чистый поток</span><strong>24 559,50 <small>BYN</small></strong><Badge tone="success">Положительный</Badge></div></div><div className="insights-grid"><section className="panel forecast-panel"><PanelTitle title="Прогноз остатка" action={<Badge tone="info">Оценка</Badge>}/><p className="panel-description">Расчёт на основе текущего демонстрационного баланса и известных плановых операций.</p><div className="forecast-number">139 760,80 <small>BYN</small></div><div className="forecast-caption"><Icon name="trend" size={15}/> Оценочный остаток на {period === "30" ? "31 декабря" : "1 марта"}</div><div className="forecast-chart"><div className="forecast-y"><span>150k</span><span>125k</span><span>100k</span></div><svg viewBox="0 0 600 180" preserveAspectRatio="none" role="img" aria-label="Демонстрационный график прогноза"><defs><linearGradient id="forecastFill" x1="0" x2="0" y1="0" y2="1"><stop offset="0%" stopColor="#A7E6C2" stopOpacity=".2"/><stop offset="100%" stopColor="#A7E6C2" stopOpacity="0"/></linearGradient></defs>{[15,65,115,165].map(y => <line key={y} x1="0" x2="600" y1={y} y2={y} stroke="#263747" strokeDasharray="4 5"/>)}<path d="M0 125 C50 118 70 106 120 110 S190 92 240 96 S300 72 360 78 S430 53 480 59 S550 35 600 24 L600 165 L0 165Z" fill="url(#forecastFill)"/><path d="M0 125 C50 118 70 106 120 110 S190 92 240 96 S300 72 360 78 S430 53 480 59 S550 35 600 24" fill="none" stroke="#A7E6C2" strokeWidth="2.5" vectorEffect="non-scaling-stroke"/><line x1="360" y1="15" x2="360" y2="165" stroke="#E8B66D" strokeDasharray="4 4"/></svg></div><div className="forecast-x"><span>1 дек</span><span>10 дек</span><span>20 дек</span><span>31 дек</span></div><div className="forecast-disclaimer"><Icon name="info" size={15}/> Прогноз является оценкой, а не гарантией будущего баланса.</div></section><section className="panel breakdown-panel"><PanelTitle title="Структура расходов"/><div className="donut-wrap"><div className="donut"><div><strong>18 240</strong><span>BYN всего</span></div></div><div className="donut-legend"><div><i className="donut-a"/>Поставщики <strong>48%</strong></div><div><i className="donut-b"/>Операционные <strong>27%</strong></div><div><i className="donut-c"/>Аренда и связь <strong>17%</strong></div><div><i className="donut-d"/>Прочее <strong>8%</strong></div></div></div><div className="fixture-label"><span/>Демонстрационные данные</div></section></div><section className="panel forecast-assumptions"><PanelTitle title="Как сформирован прогноз"/><div className="assumptions-grid"><div><span className="assumption-symbol assumption-symbol--mint"><Icon name="wallet"/></span><strong>Текущий баланс</strong><b>128 450,80 BYN</b><small>Демонстрационное значение на начало периода</small></div><div><span className="assumption-symbol assumption-symbol--blue"><Icon name="arrow-down-left"/></span><strong>Ожидаемые поступления</strong><b>+ 18 500,00 BYN</b><small>Известные плановые зачисления</small></div><div><span className="assumption-symbol assumption-symbol--amber"><Icon name="arrow-up-right"/></span><strong>Плановые расходы</strong><b>− 7 190,00 BYN</b><small>Известные обязательства и регулярные платежи</small></div></div></section></div>;
}

function PaymentReview({ onClose }: { onClose: () => void }) {
  const [decision, setDecision] = useState<"none" | "confirmed" | "rejected">("none");
  return <div className="modal-backdrop" role="presentation" onMouseDown={event => { if (event.target === event.currentTarget) onClose(); }}><section className="review-modal" role="dialog" aria-modal="true" aria-labelledby="review-title"><div className="modal-header"><div><div className="eyebrow">PAY-DEMO-001 · ДЕМО-ДАННЫЕ</div><h2 id="review-title">Проверка платежа</h2></div><button className="icon-button" onClick={onClose} aria-label="Закрыть"><Icon name="x"/></button></div>{decision === "none" ? <><div className="review-status"><Badge tone="warning">Черновик · ожидает подтверждения</Badge><strong>Платёж не отправлен</strong></div><div className="review-amount">4 850,00 <small>BYN</small></div><p className="review-purpose">Оплата поставки оборудования</p><div className="review-parties"><div><span>ПЛАТЕЛЬЩИК</span><strong>Northstar Studio</strong><small>BY** **** **** 9876</small></div><div className="review-arrow"><Icon name="arrow-down-left"/></div><div><span>ПОЛУЧАТЕЛЬ</span><strong>ООО «Северный поток»</strong><small>BY** **** **** 1234</small></div></div><div className="review-details"><div><span>Дата создания</span><strong>1 декабря 2026, 12:10</strong></div><div><span>Срок действия</span><strong>Сегодня, до 18:00</strong></div><div><span>Идентификатор</span><strong>PAY-DEMO-001</strong></div><div><span>Источник</span><strong>Синтетический сценарий</strong></div></div><div className="review-warning"><Icon name="shield" size={17}/><span>Это демонстрационный черновик. Кнопки ниже изменят только локальное состояние интерфейса и не отправят платёж.</span></div><div className="review-actions"><Button variant="danger" onClick={() => setDecision("rejected")}>Отклонить</Button><Button variant="primary" onClick={() => setDecision("confirmed")}><Icon name="check" size={16}/> Подтвердить в демо</Button></div></> : <div className="decision-state"><div className={decision === "confirmed" ? "decision-icon decision-icon--success" : "decision-icon decision-icon--danger"}><Icon name={decision === "confirmed" ? "check" : "x"} size={24}/></div><h3>{decision === "confirmed" ? "Демо-подтверждение выполнено" : "Черновик отклонён в демо"}</h3><p>{decision === "confirmed" ? "Интерфейс обновил локальное демонстрационное состояние. Реальный банковский запрос не выполнялся." : "Демонстрационный черновик отмечен как отклонённый. Никакой платёж не отправлялся."}</p><Button variant="secondary" onClick={onClose}>Закрыть</Button></div>}</section></div>;
}

function TransactionDetails({ id, onClose }: { id: string | null; onClose: () => void }) {
  if (!id) return null;
  const item = transactions.find(row => row.id === id);
  if (!item) return null;
  return <div className="modal-backdrop" role="presentation" onMouseDown={event => { if (event.target === event.currentTarget) onClose(); }}><section className="review-modal transaction-modal" role="dialog" aria-modal="true" aria-labelledby="transaction-title"><div className="modal-header"><div><div className="eyebrow">{item.id} · ДЕМО-ДАННЫЕ</div><h2 id="transaction-title">Детали операции</h2></div><button className="icon-button" onClick={onClose} aria-label="Закрыть"><Icon name="x"/></button></div><div className="transaction-detail-party"><div className={`party-avatar party-avatar--${item.tone}`}>{item.initials}</div><div><strong>{item.name}</strong><span>{item.detail}</span></div></div><div className={`review-amount ${item.kind === "in" ? "positive" : ""}`}>{item.amount} <small>{item.currency}</small></div><div className="review-details"><div><span>Дата</span><strong>{item.date}</strong></div><div><span>Статус</span><strong>{item.status}</strong></div><div><span>Идентификатор</span><strong>{item.id}</strong></div><div><span>Тип</span><strong>{item.kind === "in" ? "Поступление" : "Расход"}</strong></div></div><div className="review-warning"><Icon name="info" size={17}/><span>Детали приведены из демонстрационного набора. Это не банковская выписка.</span></div><Button variant="secondary" className="button-full" onClick={onClose}>Закрыть</Button></section></div>;
}

export default function App() {
  const [page, setPage] = useState<Page>("overview");
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [reviewOpen, setReviewOpen] = useState(false);
  const [selectedTransaction, setSelectedTransaction] = useState<string | null>(null);
  const pageInfo = pageTitles[page];
  return <div className="app-shell"><Sidebar active={page} onNavigate={setPage} open={mobileNavOpen} onClose={() => setMobileNavOpen(false)}/><div className="app-main"><Topbar onMenu={() => setMobileNavOpen(true)}/><main className="content-area"><div className="page-heading"><div><span className="page-heading-kicker">VADAROD / BUSINESS</span><h1>{pageInfo.title}</h1><p>{pageInfo.subtitle}</p></div><div className="page-heading-meta"><span className="live-dot"/>Данные для демонстрации</div></div>{page === "overview" && <Overview onNavigate={setPage} onOpenTransaction={setSelectedTransaction} onOpenPayment={() => setReviewOpen(true)}/ >}{page === "workspace" && <Workspace onPayment={() => setReviewOpen(true)}/ >}{page === "transactions" && <Transactions onSelect={setSelectedTransaction}/ >}{page === "payments" && <Payments onOpenReview={() => setReviewOpen(true)}/ >}{page === "insights" && <Insights/>}</main><footer className="app-footer"><span>VADAROD © 2026</span><span><Icon name="shield" size={13}/> Демо-среда · Реальные банковские операции недоступны</span></footer></div>{reviewOpen && <PaymentReview onClose={() => setReviewOpen(false)}/ >}<TransactionDetails id={selectedTransaction} onClose={() => setSelectedTransaction(null)}/ ></div>;
}
