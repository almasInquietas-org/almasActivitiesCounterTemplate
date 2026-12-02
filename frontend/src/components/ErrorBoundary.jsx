import React from 'react';

/**
 * ErrorBoundary — Catches unexpected render errors in the dashboard tree
 * and displays a recoverable fallback card instead of a blank screen.
 */
class ErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false };
  }

  static getDerivedStateFromError() {
    return { hasError: true };
  }

  componentDidCatch(error, errorInfo) {
    console.error('Dashboard render error:', error, errorInfo);
  }

  handleReload = () => {
    window.location.reload();
  };

  render() {
    if (this.state.hasError) {
      return (
        <main className="dashboard-shell">
          <div className="glass-card error-state" role="alert">
            <h2>Algo salió mal</h2>
            <p>No se pudo mostrar el panel en este momento.</p>
            <button type="button" className="btn-retry" onClick={this.handleReload}>
              🔄 Recargar
            </button>
          </div>
        </main>
      );
    }

    return this.props.children;
  }
}

export default ErrorBoundary;
