import Nav from "@/components/Nav";
import { ToastProvider } from "@/components/Toast";
import "./globals.css";

export const metadata = {
  title: "Job Agent",
  description: "Find hiring posts, draft emails with AI, send safely, track replies.",
};

export const viewport = { width: "device-width", initialScale: 1 };

export default function RootLayout({ children }) {
  return (
    <html lang="en">
      <body className="min-h-screen bg-gray-50 text-gray-900 antialiased">
        <a
          href="#main"
          className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:z-50 focus:rounded focus:bg-white focus:p-2"
        >
          Skip to content
        </a>
        <ToastProvider>
          <Nav />
          <main id="main" className="mx-auto max-w-7xl px-4 py-6">
            {children}
          </main>
        </ToastProvider>
      </body>
    </html>
  );
}
