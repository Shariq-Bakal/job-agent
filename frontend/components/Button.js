// A button that shows "..." and is disabled while `busy` is true.
const STYLES = {
  primary: "bg-blue-600 text-white hover:bg-blue-700",
  success: "bg-green-600 text-white hover:bg-green-700",
  danger: "bg-red-600 text-white hover:bg-red-700",
  plain: "border border-gray-300 bg-white hover:bg-gray-50",
};

export default function Button({ children, onClick, busy, disabled, variant = "primary" }) {
  return (
    <button
      onClick={onClick}
      disabled={busy || disabled}
      className={`rounded px-3 py-1.5 text-sm font-medium disabled:cursor-not-allowed disabled:opacity-50 ${STYLES[variant]}`}
    >
      {busy ? "Working..." : children}
    </button>
  );
}
