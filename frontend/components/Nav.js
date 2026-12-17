"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Suspense, useState } from "react";

// The six places in the app. `also` = other pages that belong to the same menu item.
export const LINKS = [
  { href: "/", label: "Home", icon: "⌂" },
  { href: "/jobs", label: "Jobs", icon: "▤", also: ["/apply"] },
  { href: "/drafts", label: "Drafts", icon: "✎" },
  { href: "/tracker", label: "Applications", icon: "✓", also: ["/stats"] },
  { href: "/replies", label: "Replies", icon: "✉" },
  { href: "/settings", label: "Settings", icon: "⚙" },
];

export function isActive(link, path) {
  if (link.href === "/") return path === "/";
  return [link.href, ...(link.also || [])].some((p) => path === p || path.startsWith(`${p}/`));
}

// A sidebar on a laptop; on a phone a top bar with a "Menu" button.
// Reading the URL must sit inside <Suspense> in Next.js 16; until it is known, the same
// menu shows without a highlighted page.
export default function Nav() {
  return (
    <Suspense fallback={<NavBar path="" />}>
      <CurrentNav />
    </Suspense>
  );
}

function CurrentNav() {
  return <NavBar path={usePathname() || "/"} />;
}

function NavLinks({ path, onClick }) {
  return LINKS.map((link) => {
    const active = isActive(link, path);
    return (
      <Link
        key={link.href}
        href={link.href}
        aria-current={active ? "page" : undefined}
        onClick={onClick}
        className={`flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition-colors focus-visible:outline-2 focus-visible:outline-brand ${
          active ? "bg-brand text-white" : "text-ink hover:bg-brand-light"
        }`}
      >
        <span aria-hidden="true" className="w-4 text-center">
          {link.icon}
        </span>
        {link.label}
      </Link>
    );
  });
}

function NavBar({ path }) {
  const [open, setOpen] = useState(false);
  return (
    <nav aria-label="Main">
      {/* laptop: fixed sidebar */}
      <div className="fixed inset-y-0 left-0 hidden w-56 flex-col gap-1 border-r border-line bg-surface p-4 md:flex">
        <Link href="/" className="mb-6 flex items-center gap-2 px-3 text-lg font-bold text-ink">
          <span aria-hidden="true" className="h-3 w-3 rounded-full bg-brand" />
          Job Agent
        </Link>
        <NavLinks path={path} />
      </div>
      {/* phone: top bar + folding menu */}
      <div className="sticky top-0 z-20 border-b border-line bg-surface md:hidden">
        <div className="flex items-center justify-between px-4 py-3">
          <Link href="/" className="flex items-center gap-2 font-bold text-ink">
            <span aria-hidden="true" className="h-3 w-3 rounded-full bg-brand" />
            Job Agent
          </Link>
          <button
            type="button"
            className="rounded-lg border border-line px-3 py-1.5 text-sm font-medium text-ink"
            aria-expanded={open}
            aria-controls="mobile-menu"
            onClick={() => setOpen((o) => !o)}
          >
            {open ? "Close" : "Menu"}
          </button>
        </div>
        {open && (
          <div id="mobile-menu" className="fade-in flex flex-col gap-1 border-t border-line px-4 py-3">
            <NavLinks path={path} onClick={() => setOpen(false)} />
          </div>
        )}
      </div>
    </nav>
  );
}
