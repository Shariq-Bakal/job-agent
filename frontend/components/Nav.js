"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Suspense, useState } from "react";

const LINKS = [
  { href: "/", label: "Dashboard" },
  { href: "/jobs", label: "Jobs" },
  { href: "/apply", label: "Apply manually" },
  { href: "/tracker", label: "Tracker" },
  { href: "/replies", label: "Replies" },
  { href: "/stats", label: "Stats" },
];

const isActive = (href, path) => (href === "/" ? path === "/" : path.startsWith(href));

// Top menu. On a phone the links fold into a "Menu" button.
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

function NavBar({ path }) {
  const [open, setOpen] = useState(false);
  const linkClass = (href) =>
    `rounded-lg px-3 py-2 text-sm font-medium transition focus-visible:outline-2 focus-visible:outline-blue-600 ${
      isActive(href, path) ? "bg-blue-50 text-blue-700" : "text-gray-600 hover:bg-gray-50 hover:text-gray-900"
    }`;
  const links = LINKS.map((link) => (
    <Link
      key={link.href}
      href={link.href}
      aria-current={isActive(link.href, path) ? "page" : undefined}
      className={linkClass(link.href)}
      onClick={() => setOpen(false)}
    >
      {link.label}
    </Link>
  ));
  return (
    <nav aria-label="Main" className="sticky top-0 z-20 border-b border-gray-200 bg-white/95 backdrop-blur">
      <div className="mx-auto flex max-w-7xl items-center justify-between gap-4 px-4 py-2">
        <Link href="/" className="font-bold text-gray-900">
          Job Agent
        </Link>
        <div className="hidden items-center gap-1 md:flex">{links}</div>
        <button
          type="button"
          className="rounded-lg border border-gray-300 px-3 py-1.5 text-sm md:hidden"
          aria-expanded={open}
          aria-controls="mobile-menu"
          onClick={() => setOpen((o) => !o)}
        >
          {open ? "Close" : "Menu"}
        </button>
      </div>
      {open && (
        <div id="mobile-menu" className="flex flex-col gap-1 border-t border-gray-200 px-4 py-2 md:hidden">
          {links}
        </div>
      )}
    </nav>
  );
}
