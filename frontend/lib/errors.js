// Turn any error text into something a person can read. Technical text (Python error
// names, tracebacks, very long messages) is kept, but only as "details".

const TECHNICAL = /Traceback|File "|\b[A-Z][a-zA-Z]+(Error|Exception):|\bat [\w.]+ \(|\n\s+at /;

export function isTechnical(text) {
  return Boolean(text) && (TECHNICAL.test(text) || text.length > 220);
}

// { title, text, details } for the error box.
export function explainError(text) {
  const message = String(text || "");
  if (/Cannot reach the backend/.test(message)) {
    return {
      title: "The app's server is not answering.",
      text: "It may be stopped or restarting. Start it with: scripts/service.sh start",
      details: message,
    };
  }
  if (/Failed to fetch|NetworkError|Load failed/i.test(message)) {
    return {
      title: "No connection.",
      text: "Check that the app is running, then try again.",
      details: message,
    };
  }
  if (/HTTP 5\d\d/.test(message)) {
    return { title: "The server had a problem.", text: "Please try again in a moment.", details: message };
  }
  if (isTechnical(message)) {
    return {
      title: "Something went wrong.",
      text: "Please try again. If it keeps happening, check the logs.",
      details: message,
    };
  }
  return { title: "Something went wrong.", text: message, details: null };
}

// One short line for a status error shown inside a card (e.g. the last scrape's error).
export function shortError(text) {
  if (!text) return null;
  return isTechnical(text) ? explainError(text).text : text;
}
