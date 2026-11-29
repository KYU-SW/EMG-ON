import { useState } from "react";
import type { FormEvent } from "react";
import { useAuth } from "./AuthContext";

export default function LoginPage() {
  const { login, signup } = useAuth();
  const [mode, setMode] = useState<"login" | "signup">("login");
  const [loginId, setLoginId] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      if (mode === "login") await login(loginId.trim(), password);
      else await signup(loginId.trim(), password, name.trim());
    } catch (err) {
      setError(err instanceof Error ? err.message : "문제가 생겼어요. 다시 시도해 주세요.");
    } finally {
      setBusy(false);
    }
  }

  const isLogin = mode === "login";

  return (
    <section className="my-card my-narrow">
      <h2 className="my-title">{isLogin ? "로그인" : "회원가입"}</h2>
      <p className="my-muted">
        {isLogin ? "기록을 보려면 로그인하세요." : "아이디와 비밀번호를 정하면 바로 로그인돼요."}
      </p>

      <form onSubmit={onSubmit} className="my-form">
        {!isLogin && (
          <label className="my-field">
            이름
            <input value={name} onChange={(e) => setName(e.target.value)} required />
          </label>
        )}
        <label className="my-field">
          아이디
          <input
            value={loginId}
            onChange={(e) => setLoginId(e.target.value)}
            autoComplete="username"
            required
          />
        </label>
        <label className="my-field">
          비밀번호
          <input
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            autoComplete={isLogin ? "current-password" : "new-password"}
            required
          />
        </label>

        {error && <p className="my-error" role="alert">{error}</p>}

        <button className="my-btn" type="submit" disabled={busy}>
          {busy ? "처리 중…" : isLogin ? "로그인" : "가입하기"}
        </button>
      </form>

      <button
        className="my-link"
        type="button"
        onClick={() => {
          setMode(isLogin ? "signup" : "login");
          setError("");
        }}
      >
        {isLogin ? "계정이 없나요? 회원가입" : "이미 계정이 있나요? 로그인"}
      </button>
    </section>
  );
}
