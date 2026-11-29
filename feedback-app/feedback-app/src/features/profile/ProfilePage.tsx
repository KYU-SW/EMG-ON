import { useEffect, useState } from "react";
import { apiSessions } from "../api";
import { useAuth } from "../auth/AuthContext";

export default function ProfilePage() {
  const { user, logout } = useAuth();
  const [count, setCount] = useState<number | null>(null);

  useEffect(() => {
    if (!user) return;
    let cancelled = false;
    apiSessions(user.id)
      .then((d) => !cancelled && setCount(d.length))
      .catch(() => !cancelled && setCount(null));
    return () => {
      cancelled = true;
    };
  }, [user]);

  if (!user) return null;

  return (
    <section className="my-stack">
      <h2 className="my-title">내 정보</h2>
      <div className="my-card">
        <dl className="my-dl">
          <div className="my-dl-row"><dt>이름</dt><dd>{user.name}</dd></div>
          <div className="my-dl-row"><dt>아이디</dt><dd>{user.login_id}</dd></div>
          <div className="my-dl-row">
            <dt>운동 기록</dt>
            <dd>{count === null ? "-" : `${count}회`}</dd>
          </div>
        </dl>
      </div>
      <button className="my-btn my-btn-ghost" type="button" onClick={logout}>
        로그아웃
      </button>
    </section>
  );
}
