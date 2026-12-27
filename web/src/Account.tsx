import { type FormEvent, useState } from "react";
import { call, getToken, type Profile } from "./api";
import ProfileFields, { toBody, toForm } from "./ProfileFields";

export default function Account(props: {
  profile: Profile;
  onSave: (profile: Profile) => void;
  onLogOut: () => void;
}) {
  const [value, setValue] = useState(() => toForm(props.profile));
  const [note, setNote] = useState("");
  const [problem, setProblem] = useState("");
  const [copied, setCopied] = useState("");

  const isGuest = props.profile.email.endsWith("@eval.invalid");

  const save = async (event: FormEvent) => {
    event.preventDefault();
    setNote("");
    setProblem("");
    try {
      const saved = await call<Profile>("/me", "PUT", toBody(value));
      setValue(toForm(saved));
      props.onSave(saved);
      setNote("Saved. Genie uses this from now on.");
    } catch (error) {
      setProblem((error as Error).message);
    }
  };

  const copy = async (what: string, text: string) => {
    await navigator.clipboard.writeText(text);
    setCopied(what);
  };

  return (
    <div className="page">
      <h1>Account</h1>
      <p className="quiet">
        {isGuest ? "You're a guest. Logging out ends this visit for good." : props.profile.email}
      </p>
      <form onSubmit={save} className="stack">
        <ProfileFields value={value} onChange={setValue} />
        {note && <p role="status">{note}</p>}
        {problem && (
          <p role="alert" className="problem">
            {problem}
          </p>
        )}
        <button className="primary">Save changes</button>
      </form>
      <section className="connect">
        <h2>Order from another assistant</h2>
        <p>
          Any assistant that supports MCP can order for you, with the same safety checks. Give it
          the address, and the token as a bearer token. The token gives full access to this account,
          so treat it like a password.
        </p>
        <p>
          <code>{location.origin}/mcp</code>
        </p>
        <button onClick={() => copy("address", `${location.origin}/mcp`)}>
          {copied === "address" ? "Address copied" : "Copy address"}
        </button>{" "}
        <button onClick={() => copy("token", getToken() ?? "")}>
          {copied === "token" ? "Token copied" : "Copy token"}
        </button>
      </section>
      <button className="link" onClick={props.onLogOut}>
        Log out
      </button>
    </div>
  );
}
