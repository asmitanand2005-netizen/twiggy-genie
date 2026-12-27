import { useCallback, useEffect, useState } from "react";
import { ApiError, call, type Cart, getToken, type Profile, setToken } from "./api";
import Account from "./Account";
import Browse from "./Browse";
import CartPanel from "./CartPanel";
import Chat from "./Chat";
import Orders from "./Orders";
import { currentTheme, pickTheme } from "./theme";
import Welcome from "./Welcome";

const PAGES = { chat: "Genie", browse: "Restaurants", orders: "Orders", account: "Account" };
type Page = keyof typeof PAGES;

const pageInUrl = (): Page => {
  const page = location.hash.slice(1);
  return page in PAGES ? (page as Page) : "chat";
};

export default function App() {
  const [profile, setProfile] = useState<Profile | null>(null);
  const [loading, setLoading] = useState(getToken() !== null);
  const [problem, setProblem] = useState("");
  const [page, setPage] = useState(pageInUrl);
  const [cart, setCart] = useState<Cart | null>(null);
  const [cartOpen, setCartOpen] = useState(false);
  const [theme, setTheme] = useState(currentTheme);
  const [reviewRequest, setReviewRequest] = useState(0);

  const refreshCart = useCallback(async () => {
    // A failed refresh keeps the last cart. It never hides a receipt or stops the chat.
    setCart(await call<Cart>("/cart").catch(() => call<Cart>("/cart")));
  }, []);

  const logIn = useCallback(async () => {
    setLoading(true);
    setProblem("");
    try {
      setProfile(await call<Profile>("/me"));
      refreshCart().catch(() => {});
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) setToken(null);
      else setProblem((error as Error).message);
    }
    setLoading(false);
  }, [refreshCart]);

  useEffect(() => {
    if (getToken()) logIn();
    const onHash = () => setPage(pageInUrl());
    addEventListener("hashchange", onHash);
    return () => removeEventListener("hashchange", onHash);
  }, [logIn]);

  const logOut = () => {
    call("/auth/logout", "POST").catch(() => {});
    setToken(null);
    setProfile(null);
    setCart(null);
    localStorage.removeItem("twiggy_chat");
    location.hash = "";
  };

  if (loading) return <p className="splash">Waking up the kitchen…</p>;
  if (problem)
    return (
      <div className="splash">
        <p>{problem}</p>
        <button className="primary" onClick={logIn}>
          Try again
        </button>
      </div>
    );
  if (!profile) return <Welcome onLogIn={logIn} />;

  const count = cart?.items.reduce((sum, item) => sum + item.quantity, 0) ?? 0;
  return (
    <div className="app">
      <header>
        <a className="logo" href="#chat">
          Twiggy
        </a>
        <nav aria-label="Main">
          {Object.entries(PAGES).map(([key, name]) => (
            <a key={key} href={`#${key}`} aria-current={page === key ? "page" : undefined}>
              {name}
            </a>
          ))}
        </nav>
        <button
          className="theme"
          onClick={() => {
            const next = theme === "dark" ? "light" : "dark";
            pickTheme(next);
            setTheme(next);
          }}
        >
          {theme === "dark" ? "Light theme" : "Dark theme"}
        </button>
        <button className="cart-button" onClick={() => setCartOpen(true)}>
          Cart{count > 0 && ` · ${count}`}
        </button>
      </header>
      <div className="columns">
        <main>
          {/* The chat stays mounted, so a reply still arrives while another page is open. */}
          <div hidden={page !== "chat"} className="fill">
            <Chat profile={profile} onCartChange={refreshCart} reviewRequest={reviewRequest} />
          </div>
          {/* A new guest changes which dishes are safe, so the page starts again. */}
          {page === "browse" && <Browse key={JSON.stringify(cart?.guests ?? [])} city={profile.city} onCart={setCart} />}
          {page === "orders" && <Orders />}
          {page === "account" && (
            <Account
              profile={profile}
              onSave={(saved) => {
                setProfile(saved);
                refreshCart().catch(() => {});
              }}
              onLogOut={logOut}
            />
          )}
        </main>
        <CartPanel
          cart={cart}
          open={cartOpen}
          onClose={() => setCartOpen(false)}
          onCart={setCart}
          onReview={() => {
            setCartOpen(false);
            location.hash = "chat";
            setReviewRequest((n) => n + 1);
          }}
        />
      </div>
    </div>
  );
}
