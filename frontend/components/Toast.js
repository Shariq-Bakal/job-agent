"use client";
import { createContext, useCallback, useContext, useRef, useState } from "react";

// One short message at the bottom of the screen ("Marked as applied. Undo"), read out by
// screen readers. It goes away by itself after a few seconds.
const ToastContext = createContext(() => {});
const SHOW_MS = 6000;

export function ToastProvider({ children }) {
  const [toast, setToast] = useState(null);
  const timer = useRef(null);

  const show = useCallback((text, action) => {
    clearTimeout(timer.current);
    setToast({ text, action, id: Date.now() });
    timer.current = setTimeout(() => setToast(null), SHOW_MS);
  }, []);

  return (
    <ToastContext.Provider value={show}>
      {children}
      <div
        aria-live="polite"
        className="pointer-events-none fixed inset-x-0 bottom-4 z-30 flex justify-center px-4"
      >
        {toast && (
          <div
            key={toast.id}
            className="pointer-events-auto flex items-center gap-4 rounded-xl bg-gray-900 px-4 py-2 text-sm text-white shadow-lg"
          >
            <span>{toast.text}</span>
            {toast.action && (
              <button
                type="button"
                className="font-semibold text-amber-300 hover:underline"
                onClick={() => {
                  toast.action.onClick();
                  setToast(null);
                }}
              >
                {toast.action.label}
              </button>
            )}
          </div>
        )}
      </div>
    </ToastContext.Provider>
  );
}

export const useToast = () => useContext(ToastContext);
