import { Component, StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import 'leaflet/dist/leaflet.css'
import './styles.css'
import './auth.css'
import App from './App.jsx'

class RenderBoundary extends Component {
  state = { error: null }

  static getDerivedStateFromError(error) {
    return { error }
  }

  render() {
    if (this.state.error) {
      return <main className="boot-fallback" role="alert">
        <span className="boot-brand">traveling<span>Fox</span></span>
        <h1>The page hit a startup error.</h1>
        <p>Reload the page. If the problem continues, share this message so it can be fixed:</p>
        <pre>{String(this.state.error)}</pre>
      </main>
    }
    return this.props.children
  }
}

createRoot(document.getElementById('root')).render(<StrictMode><RenderBoundary><App /></RenderBoundary></StrictMode>)
