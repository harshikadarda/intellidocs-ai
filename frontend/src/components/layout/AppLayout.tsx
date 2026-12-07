import { useCallback, useState } from "react";
import { Outlet, useLocation } from "react-router-dom";
import { useConversations } from "../../hooks/useConversations";
import { Header } from "./Header";
import { Sidebar } from "./Sidebar";
import { VideoAtmosphere } from "../common/VideoAtmosphere";

function resolvePageTitle(pathname: string): string {
  if (pathname.startsWith("/chat")) return "AI Document Chat";
  if (pathname.startsWith("/documents")) return "Documents";
  if (pathname.startsWith("/settings")) return "Settings";
  return "Dashboard";
}

export function AppLayout() {
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const location = useLocation();
  const { conversations, create, refresh } = useConversations();

  const closeSidebar = useCallback(() => setSidebarOpen(false), []);

  return (
    <div className="app-layout">
      <VideoAtmosphere variant="workspace" />
      <Sidebar
        open={sidebarOpen}
        onClose={closeSidebar}
        conversations={conversations}
        onCreateConversation={create}
      />
      <div className="layout-main">
        <Header
          title={resolvePageTitle(location.pathname)}
          onOpenSidebar={() => setSidebarOpen(true)}
        />
        <main className="main-scroll">
          <Outlet context={{ refreshSidebarConversations: refresh }} />
        </main>
      </div>
    </div>
  );
}
