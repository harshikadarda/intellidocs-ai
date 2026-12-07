import { Menu } from "lucide-react";

interface HeaderProps {
  title: string;
  onOpenSidebar: () => void;
}

export function Header({ title, onOpenSidebar }: HeaderProps) {
  return (
    <header className="app-header">
      <div className="header-left">
        <button
          type="button"
          className="mobile-menu-btn"
          onClick={onOpenSidebar}
          aria-label="Open navigation menu"
        >
          <Menu size={18} aria-hidden="true" />
        </button>
        <h2 className="header-title">{title}</h2>
      </div>
      <div className="header-tagline">Your Documents. One Intelligent Assistant.</div>
    </header>
  );
}
