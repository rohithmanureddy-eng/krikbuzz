import { Component } from "react";

export default class ErrorBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false, error: null };
  }

  static getDerivedStateFromError(error) {
    return { hasError: true, error };
  }

  componentDidCatch(error, info) {
    console.error("Krikbuzz Live render error:", error, info);
  }

  render() {
    if (this.state.hasError) {
      return (
        <div
          role="alert"
          className="flex min-h-screen items-center justify-center bg-[#060a14] p-6 text-slate-100"
        >
          <div className="max-w-md rounded-2xl border border-rose-500/40 bg-[#0b1222] p-6 text-center shadow-xl">
            <h1 className="text-lg font-bold text-white">Something went wrong</h1>
            <p className="mt-2 text-xs text-rose-200/90">
              {this.state.error?.message || "An unexpected rendering error occurred."}
            </p>
            <button
              type="button"
              onClick={() => window.location.reload()}
              className="mt-5 rounded-xl bg-emerald-500 px-4 py-2 text-xs font-semibold text-slate-950 transition hover:bg-emerald-400"
            >
              Reload Page
            </button>
          </div>
        </div>
      );
    }

    return this.props.children;
  }
}
