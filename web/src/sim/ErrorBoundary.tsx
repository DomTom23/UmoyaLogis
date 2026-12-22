import { Component, type ReactNode } from "react";

/** Błąd w widoku Symulatora nie białym ekranem: komunikat i przycisk ponowienia (dane są na serwerze, więc nic nie ginie). */
export class ErrorBoundary extends Component<{ children: ReactNode }, { error: Error | null }> {
  state = { error: null as Error | null };
  static getDerivedStateFromError(error: Error) { return { error }; }
  render() {
    if (!this.state.error) return this.props.children;
    return (
      <main className="page"><div className="card"><div className="empty" role="alert">
        <p><b>Coś poszło nie tak w Symulatorze.</b></p>
        <p className="small">{this.state.error.message}</p>
        <p className="small">Wczytane oferty są zapisane na serwerze - po ponowieniu wrócą.</p>
        <button className="btn primary" onClick={() => this.setState({ error: null })}>Spróbuj ponownie</button>{" "}
        <button className="btn" onClick={() => location.reload()}>Odśwież stronę</button>
      </div></div></main>
    );
  }
}
