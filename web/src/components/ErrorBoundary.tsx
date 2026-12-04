import { Component, type ReactNode } from "react";
import { asset } from "../lib/asset";

export class ErrorBoundary extends Component<{ children: ReactNode; where: string }, { error: Error | null }> {
  state = { error: null as Error | null };
  static getDerivedStateFromError(error: Error) { return { error }; }
  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div role="alert" className="mx-auto max-w-xl px-6 py-24">
        <h1 className="text-h1">The {this.props.where} stopped working</h1>
        <p className="mt-4 text-body">Something in the page failed while drawing: <code className="text-label">{this.state.error.message}</code>.</p>
        <p className="mt-2 text-body">Reloading usually fixes it. The underlying data files are listed in <a href={asset("/data/manifest.json")}>the data manifest</a>.</p>
        <button type="button" onClick={() => location.reload()} className="mt-6 cursor-pointer rounded-control border border-ink-2 px-3 py-1.5 text-label hover:bg-panel">Reload the page</button>
      </div>
    );
  }
}
