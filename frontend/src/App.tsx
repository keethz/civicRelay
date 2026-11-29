import { BrowserRouter, Routes, Route, NavLink } from 'react-router-dom';
import ReportPage from './pages/ReportPage';
import MapPage from './pages/MapPage';
import AgencyDashboard from './pages/AgencyDashboard';
import AlertsPage from './pages/AlertsPage';
import AccountabilityPage from './pages/AccountabilityPage';
import ImpactPage from './pages/ImpactPage';
import './App.css';

export default function App() {
  return (
    <BrowserRouter>
      <nav className="nav-bar">
        <span className="nav-brand">🏙 CivicRelay</span>
        <div className="nav-links">
          <NavLink to="/" end>Map</NavLink>
          <NavLink to="/report">Report Issue</NavLink>
          <NavLink to="/impact">Impact</NavLink>
          <NavLink to="/accountability">Accountability</NavLink>
          <NavLink to="/agency">Agency Dashboard</NavLink>
          <NavLink to="/alerts">My Alerts</NavLink>
        </div>
      </nav>
      <main className="main-content">
        <Routes>
          <Route path="/" element={<MapPage />} />
          <Route path="/report" element={<ReportPage />} />
          <Route path="/impact" element={<ImpactPage />} />
          <Route path="/accountability" element={<AccountabilityPage />} />
          <Route path="/agency" element={<AgencyDashboard />} />
          <Route path="/alerts" element={<AlertsPage />} />
        </Routes>
      </main>
    </BrowserRouter>
  );
}
