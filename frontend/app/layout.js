import Link from "next/link";
import "./globals.css";

export const metadata = {
  title: "Job Agent",
  description: "Find hiring posts, draft emails with AI, send safely, track replies.",
};

const LINKS = [
  { href: "/", label: "Dashboard" },
  { href: "/jobs", label: "Jobs" },
  { href: "/apply", label: "Apply manually" },
  { href: "/tracker", label: "Tracker" },
  { href: "/replies", label: "Replies" },
];

export default function RootLayout({ children }) {
  return (
    <html lang="en">
      <body className="min-h-screen bg-gray-100 text-gray-900">
        <nav className="border-b bg-white">
          <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-x-6 gap-y-2 px-4 py-3">
            <span className="font-bold">Job Agent</span>
            {LINKS.map((link) => (
              <Link key={link.href} href={link.href} className="text-sm text-gray-600 hover:text-blue-600">
                {link.label}
              </Link>
            ))}
          </div>
        </nav>
        <main className="mx-auto max-w-7xl px-4 py-6">{children}</main>
      </body>
    </html>
  );
}
