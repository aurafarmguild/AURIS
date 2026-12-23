
"use client";

import { useEffect, useState } from "react";
import {
  Activity,
  AlertTriangle,
  ArrowDownRight,
  ArrowUpRight,
  Bell,
  BrainCircuit,
  Building2,
  ChevronDown,
  CircleDot,
  CloudRain,
  Cpu,
  Gauge,
  GitBranch,
  Layers3,
  Map,
  Menu,
  Network,
  Search,
  ShieldCheck,
  Waves,
  Zap,
} from "lucide-react";

import CityMap from "@/components/city-map";

type BackendStatus = "checking" | "online" | "offline";

const incidents = [
  {
    id: "INC-001",
    title: "Traffic congestion",
    location: "Bengaluru · Demo location",
    severity: "High",
    time: "12 min ago",
    color: "amber",
  },
  {
    id: "INC-002",
    title: "Infrastructure anomaly",
    location: "Mumbai · Demo location",
    severity: "Critical",
    time: "24 min ago",
    color: "red",
  },
  {
    id: "INC-003",
    title: "Network monitoring alert",
    location: "Chennai · Demo location",
    severity: "Low",
    time: "38 min ago",
    color: "green",
  },
];

const engines = [
  {
    name: "ORACLE",
    role: "Event intelligence",
    description: "Event detection and classification",
    icon: BrainCircuit,
    color: "blue",
  },
  {
  name: "SENTINEL",
  role: "Traffic intelligence",
  description: "Real-time vehicle detection and congestion monitoring",
  icon: ShieldCheck,
  color: "purple",
  href: "/sentinel",
  },
  {
    name: "PULSE",
    role: "Infrastructure intelligence",
    description: "Mapping infrastructure dependencies",
    icon: Network,
    color: "cyan",
  },
  {
    name: "BUTTERFLY",
    role: "Predictive simulation",
    description: "Forecasting cascading consequences",
    icon: GitBranch,
    color: "orange",
  },
];

export default function Home() {
  const [backendStatus, setBackendStatus] =
    useState<BackendStatus>("checking");
  const [sidebarOpen, setSidebarOpen] = useState(false);

  useEffect(() => {
    let active = true;

    async function checkBackend() {
      try {
        const response = await fetch(
          "http://127.0.0.1:8000/api/v1/health",
          { cache: "no-store" }
        );

        if (!response.ok) throw new Error("Backend unavailable");

        if (active) setBackendStatus("online");
      } catch {
        if (active) setBackendStatus("offline");
      }
    }

    checkBackend();
    const interval = window.setInterval(checkBackend, 15000);

    return () => {
      active = false;
      window.clearInterval(interval);
    };
  }, []);

  const navigation = [
    { label: "Overview", icon: Gauge, href: "#overview" },
    { label: "Live city map", icon: Map, href: "#city-map" },
    { label: "Intelligence", icon: BrainCircuit, href: "#engines" },
    { label: "SENTINEL", icon: ShieldCheck, href: "/sentinel" },
    { label: "Infrastructure", icon: Building2, href: "#infrastructure" },
    { label: "Simulation lab", icon: GitBranch, href: "#engines" },
    { label: "Incidents", icon: AlertTriangle, href: "#incidents" },
  ];

  return (
    <main className="nexus-shell">
      <aside className={`sidebar ${sidebarOpen ? "sidebar-open" : ""}`}>
        <div className="brand">
          <div className="brand-symbol">
            <Activity size={23} />
          </div>
          <div>
            <div className="brand-name">NEXUS</div>
            <div className="brand-subtitle">URBAN INTELLIGENCE</div>
          </div>
        </div>

        <div className="workspace-label">WORKSPACE</div>

        <nav className="navigation">
          {navigation.map((item, index) => {
            const Icon = item.icon;

            return (
              <a
                key={item.label}
                href={item.href}
                onClick={() => setSidebarOpen(false)}
                className={`nav-item ${index === 0 ? "active" : ""}`}
              >
                <Icon size={18} />
                <span>{item.label}</span>
                {item.label === "Incidents" && (
                  <span className="nav-count">3</span>
                )}
              </a>
            );
          })}
        </nav>

        <div className="sidebar-bottom">
          <div className="system-card">
            <div className="system-card-top">
              <span className="system-dot" />
              SYSTEM STATUS
            </div>
            <div className="system-status-text">
              {backendStatus === "online"
                ? "Backend connected"
                : backendStatus === "offline"
                  ? "Backend unavailable"
                  : "Connecting..."}
            </div>
            <div className="system-caption">
              API connectivity monitor
            </div>
          </div>

          <div className="operator">
            <div className="operator-avatar">OP</div>
            <div className="operator-details">
              <strong>City Operator</strong>
              <span>Administrator</span>
            </div>
            <ChevronDown size={16} />
          </div>
        </div>
      </aside>

      {sidebarOpen && (
        <button
          className="sidebar-backdrop"
          onClick={() => setSidebarOpen(false)}
          aria-label="Close navigation"
        />
      )}

      <section className="main-content" id="overview">
        <header className="topbar">
          <div className="topbar-left">
            <button
              className="mobile-menu"
              onClick={() => setSidebarOpen(!sidebarOpen)}
              aria-label="Toggle navigation"
            >
              <Menu size={21} />
            </button>
            <div>
              <div className="breadcrumb">
                WORKSPACE <span>/</span> OVERVIEW
              </div>
              <h1>City Intelligence Center</h1>
            </div>
          </div>

          <div className="topbar-actions">
            <div className="live-indicator">
              <span className="live-dot" />
              DEMO ENVIRONMENT
            </div>
            <button className="icon-button" aria-label="Search">
              <Search size={19} />
            </button>
            <button className="icon-button notification-button" aria-label="Notifications">
              <Bell size={19} />
              <span />
            </button>
            <div className="topbar-avatar">OP</div>
          </div>
        </header>

        <div className="dashboard">
          <div className="welcome-row">
            <div>
              <h2>Urban overview</h2>
              <p>Monitor infrastructure. Understand events. Anticipate impact.</p>
            </div>
            <div className="environment-label">
              <CircleDot size={14} />
              INITIAL PROTOTYPE
            </div>
          </div>

          <section className="metrics-grid">
            <MetricCard
              label="CITY HEALTH INDEX"
              value="86.4"
              unit="/ 100"
              trend="+2.4%"
              description="Illustrative demo metric"
              icon={<Activity size={19} />}
              color="cyan"
            />
            <MetricCard
              label="ACTIVE INCIDENTS"
              value="03"
              trend="+1 today"
              description="Illustrative demo data"
              icon={<AlertTriangle size={19} />}
              color="orange"
            />
            <MetricCard
              label="INFRASTRUCTURE"
              value="94.2%"
              trend="+0.8%"
              description="Illustrative demo metric"
              icon={<Layers3 size={19} />}
              color="blue"
            />
            <MetricCard
              label="SYSTEM UPTIME"
              value="99.9%"
              trend="Stable"
              description="Illustrative demo metric"
              icon={<Cpu size={19} />}
              color="purple"
            />
          </section>

          <section className="map-section" id="city-map">
            <div className="section-heading">
              <div>
                <div className="section-eyebrow">GEOSPATIAL INTELLIGENCE</div>
                <h3>City monitoring map</h3>
                <p>Illustrative monitoring points across India</p>
              </div>
              <button className="secondary-button">
                <Layers3 size={16} />
                Map layers
              </button>
            </div>

            <div className="map-wrapper">
              <CityMap />

              <div className="map-overlay map-overlay-top">
                <span className="map-status-dot" />
                GEOSPATIAL VIEW
              </div>

              <div className="map-legend">
                <strong>MAP LEGEND</strong>
                <span><i className="legend-dot red" /> Critical</span>
                <span><i className="legend-dot amber" /> Warning</span>
                <span><i className="legend-dot green" /> Monitoring</span>
              </div>

              <div className="map-disclaimer">
                DEMO MARKERS · NOT LIVE INCIDENTS
              </div>
            </div>
          </section>

          <section className="lower-grid">
            <div className="panel" id="incidents">
              <div className="panel-heading">
                <div>
                  <div className="section-eyebrow">EVENT MONITORING</div>
                  <h3>Recent incidents</h3>
                </div>
                <button className="text-button">View all <ArrowUpRight size={14} /></button>
              </div>

              <div className="incident-list">
                {incidents.map((incident) => (
                  <div className="incident-row" key={incident.id}>
                    <div className={`incident-icon ${incident.color}`}>
                      <AlertTriangle size={17} />
                    </div>
                    <div className="incident-info">
                      <strong>{incident.title}</strong>
                      <span>{incident.location}</span>
                    </div>
                    <div className="incident-meta">
                      <span className={`severity ${incident.color}`}>
                        {incident.severity}
                      </span>
                      <span className="incident-time">{incident.time}</span>
                    </div>
                  </div>
                ))}
              </div>
            </div>

            <div className="panel" id="infrastructure">
              <div className="panel-heading">
                <div>
                  <div className="section-eyebrow">CITY SYSTEMS</div>
                  <h3>Infrastructure health</h3>
                </div>
                <button className="icon-button small" aria-label="Infrastructure options">
                  <ChevronDown size={17} />
                </button>
              </div>

              <InfrastructureRow
                icon={<Activity size={17} />}
                label="Road networks"
                value="92%"
                progress={92}
                color="cyan"
              />
              <InfrastructureRow
                icon={<Zap size={17} />}
                label="Power networks"
                value="97%"
                progress={97}
                color="purple"
              />
              <InfrastructureRow
                icon={<Waves size={17} />}
                label="Water systems"
                value="88%"
                progress={88}
                color="blue"
              />
              <InfrastructureRow
                icon={<Building2 size={17} />}
                label="Public infrastructure"
                value="95%"
                progress={95}
                color="green"
              />
              <p className="data-note">All values are illustrative placeholders.</p>
            </div>
          </section>

          <section className="engines-section" id="engines">
            <div className="section-heading">
              <div>
                <div className="section-eyebrow">INTELLIGENCE ARCHITECTURE</div>
                <h3>NEXUS intelligence engines</h3>
                <p>Four specialized engines working as one system</p>
              </div>
              <span className="prototype-tag">PROTOTYPE</span>
            </div>

            <div className="engine-grid">
              {engines.map((engine) => {
                const Icon = engine.icon;

                return (
                  <div className="engine-card" key={engine.name}>
                  <div className={`engine-icon ${engine.color}`}>
                    <Icon size={21} />
                    </div>
                    
                    <div className="engine-title-row">
                    <strong>{engine.name}</strong>
                    <span className="engine-status">
                    {engine.href ? "AVAILABLE" : "PLANNED"}
                    </span>
                    </div>

                    <div className="engine-role">{engine.role}</div>
    <p>{engine.description}</p>

    {engine.href && (
      <a
        href={engine.href}
        className="text-button"
        style={{ display: "inline-flex", marginTop: "12px" }}
      >
        Open dashboard <ArrowUpRight size={14} />
      </a>
    )}
  </div>
);
              })}
            </div>
          </section>

          <footer className="dashboard-footer">
            <span>PROJECT NEXUS · THE NERVOUS SYSTEM OF A CITY</span>
            <span>VERSION 0.1.0 · DEVELOPMENT BUILD</span>
          </footer>
        </div>
      </section>
    </main>
  );
}

function MetricCard({
  label,
  value,
  unit,
  trend,
  description,
  icon,
  color,
}: {
  label: string;
  value: string;
  unit?: string;
  trend: string;
  description: string;
  icon: React.ReactNode;
  color: string;
}) {
  return (
    <div className="metric-card">
      <div className="metric-top">
        <span>{label}</span>
        <div className={`metric-icon ${color}`}>{icon}</div>
      </div>
      <div className="metric-value">
        {value}<small>{unit}</small>
      </div>
      <div className="metric-bottom">
        <span className="metric-trend"><ArrowUpRight size={14} /> {trend}</span>
        <span>{description}</span>
      </div>
    </div>
  );
}

function InfrastructureRow({
  icon,
  label,
  value,
  progress,
  color,
}: {
  icon: React.ReactNode;
  label: string;
  value: string;
  progress: number;
  color: string;
}) {
  return (
    <div className="infrastructure-row">
      <div className={`infrastructure-icon ${color}`}>{icon}</div>
      <div className="infrastructure-content">
        <div className="infrastructure-label">
          <span>{label}</span>
          <strong>{value}</strong>
        </div>
        <div className="progress-track">
          <div
            className={`progress-fill ${color}`}
            style={{ width: `${progress}%` }}
          />
        </div>
      </div>
    </div>
  );
}
