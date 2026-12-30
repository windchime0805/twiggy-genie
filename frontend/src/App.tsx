import { FormEvent, KeyboardEvent as ReactKeyboardEvent, ReactNode, useEffect, useRef, useState } from "react";
import { api, Cart, ChatMessage, ChatResponse, Conversation, Dish, Profile, Restaurant } from "./api";

const suggestions = [
  "Find affordable biryani near me",
  "Show vegetarian restaurants",
  "Suggest dinner within ₹500",
  "Find paneer dishes",
];
type Theme = "day" | "night";
const initialTheme = (): Theme => {
  const saved = localStorage.getItem("twiggy_theme");
  if (saved === "day" || saved === "night") return saved;
  return window.matchMedia?.("(prefers-color-scheme: dark)").matches ? "night" : "day";
};
const blankProfile: Profile = { city: "Bengaluru", diet: "veg", budget: 500, allergens: [], address: "" };
const currency = (value: unknown) => `₹${Number(value ?? 0).toLocaleString("en-IN")}`;
const messageOf = (error: unknown) => error instanceof Error ? error.message : "Something went wrong. Please try again.";

export default function App() {
  const [token, setToken] = useState(() => sessionStorage.getItem("twiggy_token") ?? "");
  const [profile, setProfile] = useState<Profile | null>(null);
  const [genieMode, setGenieMode] = useState<"demo" | "gemini" | "unavailable">("unavailable");
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [activeId, setActiveId] = useState("");
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [latest, setLatest] = useState<ChatResponse | null>(null);
  const [cart, setCart] = useState<Cart | null>(null);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [booting, setBooting] = useState(Boolean(token));
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [toast, setToast] = useState("");
  const [deleteTarget, setDeleteTarget] = useState<Conversation | null>(null);
  const [theme, setTheme] = useState<Theme>(initialTheme);
  const [cartOpen, setCartOpen] = useState(false);
  const scrollRef = useRef<HTMLDivElement>(null);
  const cartToggleRef = useRef<HTMLButtonElement>(null);
  const cartCloseRef = useRef<HTMLButtonElement>(null);
  const cartPanelRef = useRef<HTMLElement>(null);
  const cartWasOpen = useRef(false);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem("twiggy_theme", theme);
  }, [theme]);

  const logout = () => {
    sessionStorage.removeItem("twiggy_token");
    setToken(""); setProfile(null); setConversations([]); setActiveId(""); setMessages([]); setLatest(null); setCart(null);
  };

  useEffect(() => {
    const unauthorized = () => logout();
    window.addEventListener("twiggy:unauthorized", unauthorized);
    return () => window.removeEventListener("twiggy:unauthorized", unauthorized);
  }, []);

  useEffect(() => {
    if (!token) { setBooting(false); return; }
    let live = true;
    setBooting(true);
    Promise.all([api.profile(token), api.conversations(token), api.cart(token), api.genieMode(token)])
      .then(async ([user, rows, currentCart, mode]) => {
        if (!live) return;
        setProfile(user); setConversations(rows); setCart(currentCart); setGenieMode(mode.mode);
        if (rows.length) {
          const detail = await api.conversation(token, rows[0].id);
          if (live) { setActiveId(rows[0].id); setMessages(detail.messages); }
        } else {
          if (live) { setActiveId(""); setMessages([]); }
        }
      })
      .catch((error: unknown) => { if (live) setToast(messageOf(error)); })
      .finally(() => { if (live) setBooting(false); });
    return () => { live = false; };
  }, [token]);

  useEffect(() => {
    if (scrollRef.current) scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
  }, [messages, latest, busy]);

  useEffect(() => {
    const closeDrawers = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setSidebarOpen(false);
        setCartOpen(false);
      }
    };
    window.addEventListener("keydown", closeDrawers);
    return () => window.removeEventListener("keydown", closeDrawers);
  }, []);

  useEffect(() => {
    if (!cartOpen) {
      if (cartWasOpen.current) cartToggleRef.current?.focus();
      cartWasOpen.current = false;
      return;
    }
    cartWasOpen.current = true;
    setSidebarOpen(false);
    document.querySelectorAll<HTMLElement>(".sidebar, .topbar, .chat-column").forEach((panel) => panel.setAttribute("inert", ""));
    cartCloseRef.current?.focus();
    const trapFocus = (event: KeyboardEvent) => {
      if (event.key !== "Tab") return;
      const focusable = cartPanelRef.current?.querySelectorAll<HTMLElement>(
        'button:not(:disabled), [href], input:not(:disabled), select:not(:disabled), textarea:not(:disabled), [tabindex]:not([tabindex="-1"])',
      );
      if (!focusable?.length) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };
    document.addEventListener("keydown", trapFocus);
    return () => document.removeEventListener("keydown", trapFocus);
  }, [cartOpen]);

  useEffect(() => {
    if (cartOpen) return;
    document.querySelectorAll<HTMLElement>(".sidebar, .topbar, .chat-column").forEach((panel) => panel.removeAttribute("inert"));
  }, [cartOpen]);

  useEffect(() => {
    if (!toast) return;
    const timer = window.setTimeout(() => setToast(""), 4200);
    return () => window.clearTimeout(timer);
  }, [toast]);

  const acceptToken = async (newToken: string) => {
    sessionStorage.setItem("twiggy_token", newToken);
    setToken(newToken);
  };

  const selectConversation = async (id: string) => {
    if (!token || id === activeId || busy) return;
    setBusy(true); setSidebarOpen(false); setLatest(null);
    try {
      const detail = await api.conversation(token, id);
      setActiveId(id); setMessages(detail.messages);
    } catch (error) { setToast(messageOf(error)); }
    finally { setBusy(false); }
  };

  const newConversation = async () => {
    if (!token || busy) return;
    setBusy(true);
    try {
      const row = await api.createConversation(token);
      setConversations((current) => [row, ...current]); setActiveId(row.id); setMessages([]); setLatest(null); setSidebarOpen(false);
    } catch (error) { setToast(messageOf(error)); }
    finally { setBusy(false); }
  };

  const deleteConversation = (id: string) => {
    if (!token || busy) return;
    const conversation = conversations.find((item) => item.id === id);
    if (conversation) setDeleteTarget(conversation);
  };

  const confirmDeleteConversation = async () => {
    if (!token || busy || !deleteTarget) return;
    const id = deleteTarget.id;
    setDeleteTarget(null);
    setBusy(true);
    try {
      await api.deleteConversation(token, id);
      const rest = conversations.filter((item) => item.id !== id);
      setConversations(rest);
      if (activeId === id) {
        if (rest.length) {
          const detail = await api.conversation(token, rest[0].id);
          setActiveId(rest[0].id); setMessages(detail.messages); setLatest(null);
        }
        else { const row = await api.createConversation(token); setConversations([row]); setActiveId(row.id); setMessages([]); setLatest(null); }
      }
    } catch (error) { setToast(messageOf(error)); }
    finally { setBusy(false); }
  };

  const send = async (raw: string) => {
    const text = raw.trim();
    if (!text || !token || busy) return;
    setToast("");
    const userMessage: ChatMessage = { role: "user", content: text, created_at: new Date().toISOString() };
    setMessages((current) => [...current, userMessage]); setDraft(""); setBusy(true); setLatest(null);
    try {
      let conversationId = activeId;
      if (!conversationId) {
        const created = await api.createConversation(token);
        conversationId = created.id;
        setActiveId(created.id); setConversations((current) => [created, ...current]);
      }
      const result = await api.chat(token, conversationId, text);
      setLatest(result);
      setMessages((current) => [...current, {
        role: "assistant", content: result.message, created_at: new Date().toISOString(), response: result,
      }]);
      const [rows, currentCart] = await Promise.all([api.conversations(token), api.cart(token)]);
      setConversations(rows); setCart(currentCart);
    } catch (error) {
      setToast(messageOf(error));
      setMessages((current) => [...current, { role: "assistant", content: "I couldn’t reach Twiggy Genie just now. Your message is still here; you can try again when the connection is back.", created_at: new Date().toISOString() }]);
    } finally { setBusy(false); }
  };

  const submit = (event: FormEvent) => { event.preventDefault(); void send(draft); };
  const composerKey = (event: ReactKeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); void send(draft); }
  };

  const addDish = async (dish: Dish) => {
    if (!token || busy) return;
    setBusy(true);
    try { setCart(await api.addDish(token, dish.dish_id)); setToast(`${dish.name} added to your cart`); }
    catch (error) { setToast(messageOf(error)); }
    finally { setBusy(false); }
  };

  const quantity = async (dishId: string, next: number) => {
    if (!token || !cart || busy) return;
    setBusy(true);
    try { setCart(await api.setQuantity(token, dishId, next)); }
    catch (error) { setToast(messageOf(error)); }
    finally { setBusy(false); }
  };

  const toggleTheme = () => setTheme((current) => current === "day" ? "night" : "day");
  if (!token) return <AuthScreen onToken={acceptToken} theme={theme} onToggleTheme={toggleTheme} />;
  if (booting) return <div className="boot"><span className="brand-mark">t</span><p>Getting your table ready…</p></div>;

  const isConfirmation = latest?.status === "awaiting_confirmation" && latest.confirmation;

  return (
    <div className="app-shell">
      {sidebarOpen && <button aria-label="Close sidebar" className="mobile-scrim" onClick={() => setSidebarOpen(false)} />}
      <aside className={`sidebar ${sidebarOpen ? "sidebar-open" : ""}`} aria-hidden={cartOpen || undefined}>
        <div className="side-brand"><span className="brand-mark">t</span><span>Twiggy <b>Genie</b></span></div>
        <button className="new-chat" onClick={() => void newConversation()} disabled={busy}><span>＋</span> New conversation</button>
        <p className="side-label">YOUR CONVERSATIONS</p>
        <nav className="conversation-list" aria-label="Conversations">
          {conversations.map((item) => (
            <div className={`conversation-row ${item.id === activeId ? "active" : ""}`} key={item.id}>
              <button className="conversation-select" onClick={() => void selectConversation(item.id)} title={item.title}>
                <span className="bubble-icon">◌</span><span>{item.title || "New conversation"}</span>
              </button>
              <button className="delete-chat" aria-label={`Delete ${item.title || "conversation"}`} onClick={() => void deleteConversation(item.id)}>×</button>
            </div>
          ))}
          {!conversations.length && <p className="muted side-empty">Your conversations will appear here.</p>}
        </nav>
        <div className="side-note"><span className="note-dot" /> Made for your cravings<br /><small>Your preferences stay yours.</small></div>
      </aside>

      {cartOpen && <button aria-label="Dismiss cart overlay" tabIndex={-1} className="cart-scrim" onClick={() => setCartOpen(false)} />}
      <main className="main-panel">
        <header className="topbar" aria-hidden={cartOpen || undefined}>
          <button className="menu-toggle" aria-label="Open conversations" onClick={() => setSidebarOpen(true)}>☰</button>
          <div className="mobile-brand"><span className="brand-mark">t</span> Twiggy <b>Genie</b></div>
          <div className="topbar-right">
            {genieMode === "demo" && <span className="provider-badge" aria-label="Local deterministic demo mode">LOCAL DEMO · deterministic</span>}
            {genieMode === "gemini" && <span className="provider-badge provider-live" aria-label="Gemini provider">GEMINI</span>}
            <ThemeToggle theme={theme} onToggle={toggleTheme} />
            <button ref={cartToggleRef} className="mobile-cart-toggle" aria-label={`Open cart, ${cart?.items.reduce((sum, item) => sum + item.quantity, 0) ?? 0} items`}
              aria-expanded={cartOpen} aria-controls="cart-panel" onClick={() => setCartOpen(true)}>
              <span aria-hidden="true">▱</span><b>{cart?.items.reduce((sum, item) => sum + item.quantity, 0) ?? 0}</b>
            </button>
            {profile && <span className="location-pill"><span>⌖</span> {profile.city}</span>}
            <button className="avatar" aria-label="Sign out" title="Sign out" onClick={logout}>{profile?.city?.slice(0, 1) ?? "G"}</button>
          </div>
        </header>

        <div className="workspace">
          <section className="chat-column" aria-hidden={cartOpen || undefined}>
            <div className="chat-scroll" ref={scrollRef} aria-live="polite">
              {messages.length === 0 ? <Welcome onPrompt={(prompt) => void send(prompt)} /> : <div className="message-stack">
                {messages.map((message, index) => <Message key={`${message.created_at}-${index}`} message={message}
                  onMenu={(place) => void send(`Show me the menu at ${place.name} (${place.restaurant_id})`)}
                  onAdd={(dish) => void addDish(dish)} disabled={busy} />)}
                {busy && <div className="assistant-row"><div className="assistant-avatar">t</div><div className="thinking"><i /><i /><i /><span>Finding the good stuff</span></div></div>}
              </div>}

              {isConfirmation && <ConfirmationCard confirmation={latest!.confirmation!} busy={busy} onConfirm={() => void send("yes, place it")} onDecline={() => void send("not yet")} />}
              {latest && latest.actions.length > 0 && <div className="tool-caption">{latest.actions.map((action, i) => <span key={`${action.tool}-${i}`} className={action.status === "success" ? "tool-ok" : ""}><span>✓</span> {action.tool.replaceAll("_", " ")}</span>)}</div>}
              {messages.length > 0 && !busy && latest?.status === "completed" && <button className="retry-hint" onClick={() => void send("Can you refine those suggestions?")}>Refine these picks <span>↗</span></button>}
            </div>

            <form className="composer" onSubmit={submit}>
              <textarea aria-label="Message Twiggy Genie" placeholder="Tell me what sounds good…" value={draft} onChange={(event) => setDraft(event.target.value)} onKeyDown={composerKey} maxLength={4000} rows={1} disabled={busy} />
              <div className="composer-bottom"><span><span className="sparkle">✳</span> Genie can help you find, choose, and order.</span>
                <button aria-label="Send message" className="send-button" type="submit" disabled={busy || !draft.trim()}>{busy ? <span className="send-loading">…</span> : "↑"}</button>
              </div>
            </form>
            <p className="fine-print">Orders are simulated. Always review your order before confirming.</p>
          </section>

          <aside id="cart-panel" ref={cartPanelRef} className={`order-rail ${cartOpen ? "cart-open" : ""}`}
            role={cartOpen ? "dialog" : undefined} aria-modal={cartOpen || undefined} aria-label="Your cart">
            <div className="rail-head"><div><span className="eyebrow">YOUR ORDER</span><h2>Cart <span className="count-badge">{cart?.items.reduce((sum, item) => sum + item.quantity, 0) ?? 0}</span></h2></div>
              <button ref={cartCloseRef} className="cart-close" aria-label="Close cart" onClick={() => setCartOpen(false)}>×</button><span className="bag-icon">▱</span></div>
            {!cart?.items.length ? <div className="empty-cart"><div className="plate-icon">◉</div><b>Your cart is waiting</b><p>Good things start with a craving. Ask Genie for a recommendation or add a dish you love.</p></div> : <>
              <div className="cart-content"><div className="cart-lines">{cart.items.map((item) => <div className="cart-line" key={item.dish_id}>
                <div className="veg-marker" aria-label="Dietary item">●</div><div className="cart-info"><b>{item.name}</b><span>{currency(item.unit_price)} each</span><div className="quantity-control"><button aria-label={`Remove one ${item.name}`} disabled={busy} onClick={() => void quantity(item.dish_id, item.quantity - 1)}>−</button><span>{item.quantity}</span><button aria-label={`Add one ${item.name}`} disabled={busy} onClick={() => void quantity(item.dish_id, item.quantity + 1)}>＋</button></div></div><strong>{currency(item.unit_price * item.quantity)}</strong>
              </div>)}</div>
                {cart.warnings.map((warning) => <p className="cart-warning" key={warning}>ⓘ {warning}</p>)}
                <div className="cart-footer"><div className="cart-total"><span>Subtotal</span><b>{currency(cart.total)}</b></div>
                  <button className="checkout-button" disabled={busy} onClick={() => { setCartOpen(false); void send("Please show me a fresh order preview for my cart. Do not place an order yet."); }}>Review order <span>→</span></button>
                  <p className="checkout-note">You’ll review everything before confirming.</p>
                </div>
              </div>
            </>}
            <div className="budget-note"><span>✳</span><div><b>Your food, your way</b><p>Genie keeps your dietary preferences in mind.</p></div></div>
            {latest?.status === "order_placed" && <div className="placed-note"><b>Order confirmed</b><p>{latest.message}</p></div>}
          </aside>
        </div>
      </main>
      {toast && <div role="status" className="toast">{toast}<button aria-label="Dismiss notification" onClick={() => setToast("")}>×</button></div>}
      {deleteTarget && <DeleteConversationDialog onCancel={() => setDeleteTarget(null)} onConfirm={() => void confirmDeleteConversation()} />}
    </div>
  );
}

function Welcome({ onPrompt }: { onPrompt: (value: string) => void }) {
  return <div className="welcome">
    <div className="welcome-spark">✳</div><p className="eyebrow">A LITTLE MAGIC, A LOT OF FLAVOUR</p>
    <h1>What sounds<br /><em>good today?</em></h1>
    <p className="welcome-copy">Tell me what you’re craving. I’ll find the right spots and make ordering feel easy.</p>
    <div className="suggestions">{suggestions.map((prompt, index) => <button key={prompt} onClick={() => onPrompt(prompt)}><span>{["◒", "◉", "₹", "✳"][index]}</span>{prompt}<b>↗</b></button>)}</div>
    <div className="welcome-foot"><span>✧</span> Thoughtful picks, made around you</div>
  </div>;
}

function Message({ message, onMenu, onAdd, disabled }: {
  message: ChatMessage;
  onMenu: (place: Restaurant) => void;
  onAdd: (dish: Dish) => void;
  disabled: boolean;
}) {
  if (message.role === "user") return <div className="user-row"><div className="user-bubble">{message.content}</div></div>;
  const recommendations = message.response?.recommendations ?? [];
  const restaurants = recommendations.filter((item): item is Restaurant => typeof item.restaurant_id === "string");
  const dishes = recommendations.filter((item): item is Dish => typeof item.dish_id === "string");
  const summary = recommendations.length ? message.content.split(/\r?\n/, 1)[0] : message.content;
  const followUp = recommendations.length
    ? message.content.split(/\r?\n/).map((line) => line.trim()).filter(Boolean).reverse().find((line) => line.endsWith("?"))
    : undefined;
  return <div className="assistant-message">
    <div className="assistant-row"><div className="assistant-avatar">t</div><div className="assistant-bubble">{recommendations.length ? inlineText(summary) : <AssistantText content={message.content} />}</div></div>
    {restaurants.length > 0 && <section className="inline-recommendations" aria-label="Restaurant recommendations">
      <div className="recommendation-list">{restaurants.map((place, index) => <RestaurantCard key={place.restaurant_id} place={place}
        featured={index === 0 && restaurants.length > 1} onMenu={() => onMenu(place)} />)}</div>
    </section>}
    {dishes.length > 0 && <section className="inline-recommendations" aria-label="Dish recommendations">
      <div className="dish-grid">{dishes.map((dish) => <DishCard key={dish.dish_id} dish={dish} onAdd={() => onAdd(dish)} disabled={disabled} />)}</div>
    </section>}
    {followUp && followUp !== summary && <p className="assistant-follow-up">{inlineText(followUp)}</p>}
  </div>;
}

function cleanIncompleteMarkdown(text: string) {
  let result = text;
  for (const marker of ["**", "__", "`", "~~"]) {
    if (result.split(marker).length % 2 === 0) result = result.replaceAll(marker, "");
  }
  for (const marker of ["*", "_"]) {
    const positions = [...result.matchAll(new RegExp(`(?<!\\\\)(?<!\\${marker})\\${marker}(?!\\${marker})`, "g"))];
    if (positions.length % 2 === 1) {
      const lastMarker = positions[positions.length - 1];
      if (lastMarker?.index !== undefined) result = `${result.slice(0, lastMarker.index)}${result.slice(lastMarker.index + 1)}`;
    }
  }
  return result;
}

function inlineText(text: string): ReactNode[] {
  const source = cleanIncompleteMarkdown(text);
  const pattern = /\[([^\]]+)\]\(([^)\s]+)\)|\*\*([^*]+)\*\*|__([^_]+)__|~~([^~]+)~~|`([^`]+)`|(?<!\*)\*([^*\n]+)\*(?!\*)|(?<![\w_])_([^_\n]+)_(?![\w_])|(₹[\d,]+(?:\.\d{1,2})?)/g;
  const nodes: ReactNode[] = [];
  let cursor = 0;
  let match: RegExpExecArray | null;
  let key = 0;
  while ((match = pattern.exec(source)) !== null) {
    if (match.index > cursor) nodes.push(source.slice(cursor, match.index));
    if (match[1] !== undefined) {
      const href = match[2];
      const safe = /^(https?:|mailto:|\/|#)/i.test(href);
      nodes.push(safe ? <a key={key++} href={href} rel="noreferrer">{match[1]}</a> : match[1]);
    } else if (match[3] !== undefined || match[4] !== undefined) {
      nodes.push(<strong key={key++}>{inlineText(match[3] ?? match[4] ?? "")}</strong>);
    } else if (match[5] !== undefined) nodes.push(<del key={key++}>{match[5]}</del>);
    else if (match[6] !== undefined) nodes.push(<code key={key++}>{match[6]}</code>);
    else if (match[7] !== undefined || match[8] !== undefined) nodes.push(<em key={key++}>{inlineText(match[7] ?? match[8] ?? "")}</em>);
    else if (match[9] !== undefined) nodes.push(<strong className="price-inline" key={key++}>{match[9]}</strong>);
    cursor = pattern.lastIndex;
  }
  if (cursor < source.length) nodes.push(source.slice(cursor));
  return nodes;
}

function MarkdownBlocks({ content }: { content: string }) {
  const lines = content.replace(/\r\n?/g, "\n").split("\n");
  const blocks: ReactNode[] = [];
  let index = 0;
  let key = 0;
  const listMatch = (line: string) => line.match(/^(\s*)([-+*]|\d+[.)])\s+(.+)$/);
  const headingMatch = (line: string) => line.match(/^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$/);
  const isRule = (line: string) => /^\s{0,3}(?:-{3,}|\*{3,}|_{3,})\s*$/.test(line);
  const isTableDivider = (line: string) => /^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$/.test(line);
  const splitCells = (line: string) => line.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((cell) => cell.trim());
  const startsBlock = (at: number) => {
    const line = lines[at] ?? "";
    return headingMatch(line) || line.trim().startsWith("```") || line.trim().startsWith("~~~") || listMatch(line) || isRule(line)
      || /^\s{0,3}#{1,6}\s*$/.test(line) || /^\s*(?:[-+*]|\d+[.)])\s*$/.test(line)
      || (at + 1 < lines.length && line.includes("|") && isTableDivider(lines[at + 1]));
  };
  const parseList = (start: number): { element: ReactNode; next: number } => {
    const first = listMatch(lines[start]);
    if (!first) return { element: null, next: start + 1 };
    const baseIndent = first[1].length;
    const ordered = /^\d/.test(first[2]);
    const items: { text: string; children: ReactNode[] }[] = [];
    let cursor = start;
    while (cursor < lines.length) {
      const current = listMatch(lines[cursor]);
      if (!current) break;
      const indent = current[1].length;
      if (indent < baseIndent || (indent === baseIndent && /^\d/.test(current[2]) !== ordered)) break;
      if (indent > baseIndent) {
        const nested = parseList(cursor);
        if (items.length && nested.next > cursor) items[items.length - 1].children.push(nested.element);
        cursor = nested.next;
        continue;
      }
      items.push({ text: current[3], children: [] });
      cursor += 1;
      while (cursor < lines.length) {
        const next = listMatch(lines[cursor]);
        if (next && next[1].length > baseIndent) {
          const nested = parseList(cursor);
          items[items.length - 1].children.push(nested.element);
          cursor = nested.next;
          continue;
        }
        const nestedAfterBlank = listMatch(lines[cursor + 1] ?? "");
        if (!lines[cursor].trim() && nestedAfterBlank && nestedAfterBlank[1].length > baseIndent) {
          cursor += 1;
          continue;
        }
        if (next || !lines[cursor].trim() || lines[cursor].search(/\S/) <= baseIndent) break;
        items[items.length - 1].text += ` ${lines[cursor].trim()}`;
        cursor += 1;
      }
    }
    const listItems = items.map((item, itemIndex) => <li key={itemIndex}>{inlineText(item.text)}{item.children}</li>);
    return { element: ordered ? <ol key={`list-${key++}`}>{listItems}</ol> : <ul key={`list-${key++}`}>{listItems}</ul>, next: cursor };
  };

  while (index < lines.length) {
    const line = lines[index];
    if (!line.trim()) { index += 1; continue; }
    if (/^\s{0,3}#{1,6}\s*$/.test(line) || /^\s*(?:[-+*]|\d+[.)])\s*$/.test(line)) { index += 1; continue; }
    if (line.trim().startsWith("```") || line.trim().startsWith("~~~")) {
      const fence = line.trim().slice(0, 3);
      const language = line.trim().slice(3).trim();
      index += 1;
      const code: string[] = [];
      while (index < lines.length && !lines[index].trim().startsWith(fence)) code.push(lines[index++]);
      if (index < lines.length) index += 1;
      blocks.push(<pre key={`code-${key++}`} data-language={language || undefined}><code>{code.join("\n")}</code></pre>);
      continue;
    }
    const heading = headingMatch(line);
    if (heading) {
      const level = heading[1].length;
      const children = inlineText(heading[2]);
      const headingKey = `heading-${key++}`;
      if (level === 1) blocks.push(<h1 key={headingKey}>{children}</h1>);
      else if (level === 2) blocks.push(<h2 key={headingKey}>{children}</h2>);
      else if (level === 3) blocks.push(<h3 key={headingKey}>{children}</h3>);
      else if (level === 4) blocks.push(<h4 key={headingKey}>{children}</h4>);
      else if (level === 5) blocks.push(<h5 key={headingKey}>{children}</h5>);
      else blocks.push(<h6 key={headingKey}>{children}</h6>);
      index += 1;
      continue;
    }
    if (isRule(line)) { blocks.push(<hr key={`rule-${key++}`} />); index += 1; continue; }
    if (line.includes("|") && isTableDivider(lines[index + 1] ?? "")) {
      const header = splitCells(line);
      index += 2;
      const rows: string[][] = [];
      while (index < lines.length && lines[index].includes("|") && lines[index].trim()) rows.push(splitCells(lines[index++]));
      blocks.push(<div className="markdown-table-wrap" key={`table-${key++}`}><table><thead><tr>{header.map((cell, cellIndex) => <th key={cellIndex}>{inlineText(cell.replace(/^:|:$/g, ""))}</th>)}</tr></thead><tbody>{rows.map((row, rowIndex) => <tr key={rowIndex}>{header.map((_, cellIndex) => <td key={cellIndex}>{inlineText(row[cellIndex] ?? "")}</td>)}</tr>)}</tbody></table></div>);
      continue;
    }
    if (listMatch(line)) {
      const parsed = parseList(index);
      blocks.push(parsed.element);
      index = parsed.next;
      continue;
    }
    const paragraph = [line.trim()];
    index += 1;
    while (index < lines.length && lines[index].trim() && !startsBlock(index)) paragraph.push(lines[index++].trim());
    blocks.push(<p key={`paragraph-${key++}`}>{inlineText(paragraph.join(" "))}</p>);
  }
  return <>{blocks}</>;
}

function AssistantText({ content }: { content: string }) {
  const lines = content.replace(/\r\n?/g, "\n").split("\n");
  const blocks: ReactNode[] = [];
  let generic: string[] = [];
  let key = 0;
  const flushGeneric = () => {
    if (generic.length) blocks.push(<MarkdownBlocks key={`markdown-${key++}`} content={generic.join("\n")} />);
    generic = [];
  };
  for (let index = 0; index < lines.length; index += 1) {
    const header = lines[index].trim().match(/^\d+[.)]\s+(.+)$/);
    const body = header?.[1]?.trim() ?? "";
    const title = body.match(/^(?:\*\*|__)(.+?)(?:\*\*|__)(?:\s+\(([^()]*)\))?\s*$/);
    const firstDish = lines[index + 1]?.trim().match(/^[-*\u2022]\s+(.+)$/);
    if (!title || !firstDish) { generic.push(lines[index]); continue; }
    flushGeneric();
    const dishes = [firstDish[1]];
    index += 1;
    while (index + 1 < lines.length) {
      const nextDish = lines[index + 1].trim().match(/^[-*\u2022]\s+(.+)$/);
      if (!nextDish) break;
      dishes.push(nextDish[1]);
      index += 1;
    }
    blocks.push(<section className="text-recommendation-card" key={`card-${key++}`}>
      <header><h3>{inlineText(title[1])}</h3>{title[2] && <span>{inlineText(title[2])}</span>}</header>
      <ul>{dishes.map((dish, dishIndex) => {
        const price = dish.match(/[ \t]*(?:[-\u2013\u2014][ \t]*)?(\u20b9[ \t]*[\d,.]+)\s*$/);
        const name = price ? dish.slice(0, price.index).trim() : dish.replace(/\*\*/g, "");
        return <li key={dishIndex}><span>{inlineText(name)}</span>{price && <b>{price[1].replace(/\s+/g, "")}</b>}</li>;
      })}</ul>
    </section>);
  }
  flushGeneric();
  return <div className="assistant-formatted-text">{blocks}</div>;
}

function RestaurantCard({ place, featured, onMenu }: { place: Restaurant; featured: boolean; onMenu: () => void }) {
  const [imageFailed, setImageFailed] = useState(false);
  const imageUrl = place.image_url && /^https?:\/\//i.test(place.image_url) ? place.image_url : null;
  return <article className={`recommendation-card ${featured ? "recommendation-featured" : ""}`}>
    <div className="recommendation-art" aria-label={`${place.name} restaurant image`} role="img">
      {(!imageUrl || imageFailed) && <><span>{place.name.trim().slice(0, 1).toLocaleUpperCase()}</span><i aria-hidden="true">✳</i></>}
      {imageUrl && !imageFailed && <img src={imageUrl} alt="" loading="lazy" onError={() => setImageFailed(true)} />}
      <b>{place.is_open ? "OPEN NOW" : "CLOSED"}</b>
    </div>
    <div className="recommendation-card-head">
      <h3>{place.name}</h3>
      <span className="recommendation-meta">{place.cuisine} {"\u00b7"} {place.eta_minutes ? `${place.eta_minutes} mins` : "ETA unavailable"}</span>
      {typeof place.rating === "number" && <span className="recommendation-rating">{"\u2605"} {place.rating.toFixed(1)}</span>}
    </div>
    {place.top_dishes?.length ? <ul className="recommendation-dishes">
      {place.top_dishes.slice(0, 4).map((dish) => <li key={dish.dish_id}><span>{dish.name}</span><b>{currency(dish.price)}</b></li>)}
    </ul> : <p className="recommendation-empty">Menu details are not available yet.</p>}
    <button className="recommendation-menu" disabled={!place.is_open} onClick={onMenu}>{place.is_open ? "Explore menu" : "Currently closed"} <span>{"\u2192"}</span></button>
  </article>;
}
function DishCard({ dish, onAdd, disabled }: { dish: Dish; onAdd: () => void; disabled: boolean }) {
  return <article className="dish-card"><div className="dish-top"><span className="dish-symbol">{dish.veg_type === "nonveg" ? "◉" : "✳"}</span><span className="dish-rating">★ {dish.rating?.toFixed(1)}</span></div>
    <h3>{dish.name}</h3><p>{dish.veg_type}{dish.jain_friendly ? " · Jain friendly" : ""}</p><div className="dish-bottom"><b>{currency(dish.price)}</b><button disabled={disabled} onClick={onAdd}>＋ Add</button></div>
  </article>;
}

function ConfirmationCard({ confirmation, busy, onConfirm, onDecline }: { confirmation: Record<string, unknown>; busy: boolean; onConfirm: () => void; onDecline: () => void }) {
  const items = Array.isArray(confirmation.items) ? confirmation.items as { name?: string; quantity?: number; unit_price?: number }[] : [];
  return <section className="confirmation-card" aria-label="Order preview">
    <div className="confirmation-heading"><span>ORDER PREVIEW</span><span className="preview-lock">⌑ PRIVATE & SECURE</span></div>
    <h3>{String(confirmation.restaurant_name ?? "Your order")}</h3>
    {items.map((item, index) => <div className="preview-line" key={`${item.name}-${index}`}><span>{item.quantity} × {item.name}</span><b>{currency((item.quantity ?? 0) * (item.unit_price ?? 0))}</b></div>)}
    <div className="preview-total"><span>Total</span><b>{currency(confirmation.total)}</b></div>
    {typeof confirmation.eta_minutes === "number" && <p className="preview-eta">Estimated delivery · {confirmation.eta_minutes} min</p>}
    {Array.isArray(confirmation.warnings) && confirmation.warnings.map((warning) => <p className="cart-warning" key={String(warning)}>{String(warning)}</p>)}
    <p className="confirm-explain">Nothing is placed until you choose to confirm. Your confirmation is sent securely to Genie.</p>
    <div className="confirm-actions"><button className="confirm-yes" disabled={busy} onClick={onConfirm}>Yes, place my order <span>→</span></button><button className="confirm-no" disabled={busy} onClick={onDecline}>Not yet</button></div>
  </section>;
}

function ThemeToggle({ theme, onToggle, className = "" }: { theme: Theme; onToggle: () => void; className?: string }) {
  const next = theme === "day" ? "night" : "day";
  return <button type="button" className={`theme-toggle ${className}`} onClick={onToggle}
    aria-label={`Switch to ${next} mode`} aria-pressed={theme === "night"} title={`Switch to ${next} mode`}>
    <span aria-hidden="true">{theme === "day" ? "\u263e" : "\u2600"}</span><span>{next === "night" ? "Night" : "Day"}</span>
  </button>;
}

function DeleteConversationDialog({ onCancel, onConfirm }: { onCancel: () => void; onConfirm: () => void }) {
  const cancelRef = useRef<HTMLButtonElement>(null);
  const confirmRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    cancelRef.current?.focus();
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        onCancel();
      } else if (event.key === "Tab") {
        const first = cancelRef.current;
        const last = confirmRef.current;
        if (!first || !last) return;
        if (event.shiftKey && document.activeElement === first) {
          event.preventDefault();
          last.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
          event.preventDefault();
          first.focus();
        }
      }
    };
    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [onCancel]);

  return <div className="dialog-backdrop" onMouseDown={(event) => {
    if (event.target === event.currentTarget) onCancel();
  }}>
    <section className="dialog-card" role="alertdialog" aria-modal="true"
      aria-labelledby="delete-dialog-title" aria-describedby="delete-dialog-copy">
      <span className="dialog-eyebrow">CONVERSATION</span>
      <h2 id="delete-dialog-title">Delete this conversation?</h2>
      <p id="delete-dialog-copy">Its messages will be removed from your conversation history.</p>
      <div className="dialog-actions">
        <button ref={cancelRef} className="dialog-cancel" onClick={onCancel}>Cancel</button>
        <button ref={confirmRef} className="dialog-delete" onClick={onConfirm}>Delete conversation</button>
      </div>
    </section>
  </div>;
}

function AuthScreen({ onToken, theme, onToggleTheme }: {
  onToken: (token: string) => Promise<void>; theme: Theme; onToggleTheme: () => void;
}) {
  const [register, setRegister] = useState(false);
  const [email, setEmail] = useState(""); const [password, setPassword] = useState("");
  const [profile, setProfile] = useState<Profile>(blankProfile);
  const [loading, setLoading] = useState(false); const [error, setError] = useState("");
  const update = (key: keyof Profile, value: string | number | string[]) => setProfile((current) => ({ ...current, [key]: value }));
  const submit = async (event: FormEvent) => {
    event.preventDefault(); setError(""); setLoading(true);
    try {
      const result = register ? await api.signup({ ...profile, email, password }) : await api.login(email, password);
      await onToken(result.token);
    } catch (reason) { setError(messageOf(reason)); }
    finally { setLoading(false); }
  };
  return <main className="auth-screen">
    <section className="auth-story"><div className="side-brand"><span className="brand-mark">t</span><span>Twiggy <b>Genie</b></span></div>
      <div className="story-copy"><span className="eyebrow">YOUR NEIGHBOURHOOD, SERVED THOUGHTFULLY</span><h1>Good food<br />finds <em>you.</em></h1><p>A little helper for your next great meal. Tell Genie what you love and let’s find something lovely.</p><div className="story-orbit"><span>✳</span><i>◌</i><b>₹</b></div></div>
      <p className="story-footer">Thoughtful food discovery · Bengaluru and beyond</p>
    </section>
    <section className="auth-form-wrap"><ThemeToggle theme={theme} onToggle={onToggleTheme} className="auth-theme-toggle" /><div className="auth-form-card">
      <p className="eyebrow">{register ? "LET’S GET TO KNOW YOU" : "WELCOME BACK"}</p><h2>{register ? "Make yourself at home." : "Your next favourite is close."}</h2><p className="auth-intro">{register ? "Set a few preferences so Genie can make better picks." : "Sign in to pick up right where you left off."}</p>
      <form onSubmit={(event) => void submit(event)}>
        <label>Email address<input type="email" autoComplete="email" required value={email} onChange={(event) => setEmail(event.target.value)} placeholder="you@example.com" /></label>
        <label>Password<input type="password" autoComplete={register ? "new-password" : "current-password"} required minLength={register ? 8 : undefined} value={password} onChange={(event) => setPassword(event.target.value)} placeholder={register ? "At least 8 characters" : "Your password"} /></label>
        {register && <>
          <div className="form-two"><label>Your city<select value={profile.city} onChange={(event) => update("city", event.target.value)}>{["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"].map((city) => <option key={city}>{city}</option>)}</select></label>
            <label>Food preference<select value={profile.diet} onChange={(event) => update("diet", event.target.value)}><option value="veg">Vegetarian</option><option value="jain">Jain</option><option value="eggetarian">Eggetarian</option><option value="nonveg">No restriction</option></select></label></div>
          <div className="form-two"><label>Order budget (₹)<input type="number" min={1} max={100000} required value={profile.budget} onChange={(event) => update("budget", Number(event.target.value))} /></label>
            <label>Allergies <span className="optional">optional</span><input placeholder="e.g. peanut, dairy" value={profile.allergens.join(", ")} onChange={(event) => update("allergens", event.target.value.split(",").map((part) => part.trim()).filter(Boolean))} /></label></div>
          <label>Delivery address<input required minLength={3} maxLength={300} value={profile.address} onChange={(event) => update("address", event.target.value)} placeholder="Area, street and building" /></label>
        </>}
        {error && <p role="alert" className="form-error">{error}</p>}
        <button className="auth-submit" disabled={loading}>{loading ? "One moment…" : register ? "Create my account" : "Sign in"}<span>→</span></button>
      </form>
      <p className="auth-switch">{register ? "Already have an account?" : "New to Twiggy Genie?"} <button onClick={() => { setRegister(!register); setError(""); }}> {register ? "Sign in" : "Create an account"}</button></p>
      <p className="session-note">Your sign-in stays in this browser tab. Your preferences help us keep suggestions relevant.</p>
    </div></section>
  </main>;
}
