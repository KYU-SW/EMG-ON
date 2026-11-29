import { useState } from "react";
import { AuthProvider } from "./auth/AuthContext";
import AuthGate from "./auth/AuthGate";
import RecordsPage from "./records/RecordsPage";
import ProfilePage from "./profile/ProfilePage";
import "./features.css";

// 내 기능만 따로 확인하는 테스트용 화면입니다. 팀원 App.tsx에는 영향을 주지 않아요.
export default function MyFeaturesDemo() {
  const [tab, setTab] = useState<"records" | "profile">("records");
  return (
    <AuthProvider>
      <div className="my-page">
        <nav className="my-tabs">
          <button className={tab === "records" ? "on" : ""} onClick={() => setTab("records")}>기록</button>
          <button className={tab === "profile" ? "on" : ""} onClick={() => setTab("profile")}>내 정보</button>
        </nav>
        <AuthGate>{tab === "records" ? <RecordsPage /> : <ProfilePage />}</AuthGate>
      </div>
    </AuthProvider>
  );
}
