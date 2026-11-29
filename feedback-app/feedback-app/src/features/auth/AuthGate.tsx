import type { ReactNode } from "react";
import { useAuth } from "./AuthContext";
import LoginPage from "./LoginPage";

// 로그인한 사람에게만 children을 보여주고, 아니면 로그인 화면을 보여줍니다.
export default function AuthGate({ children }: { children: ReactNode }) {
  const { user, loading } = useAuth();
  if (loading) return <p className="my-muted">불러오는 중…</p>;
  if (!user) return <LoginPage />;
  return <>{children}</>;
}
