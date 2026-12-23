
"use client";

import { useCallback, useEffect, useState } from "react";
import {
  Activity,
  AlertTriangle,
  ArrowLeft,
  Car,
  Clock,
  Database,
  RefreshCw,
  ShieldCheck,
  Video,
} from "lucide-react";
import Link from "next/link";
import styles from "./sentinel.module.css";
console.log("SENTINEL CSS MODULE:", styles);

const API = process.env.NEXT_PUBLIC_NEXUS_API_URL ?? "http://127.0.0.1:8000";

type Metrics = {
  timestamp?: number;
  vehicles_in_roi: number;
  slow_vehicles: number;
  queue_vehicles: number;
  avg_motion_vehicle_lengths_per_sec: number;
  congestion_score: number;
  level: string;
  loop_count: number;
  frame_index: number;
};

type Status = {
  status: string;
  error: string | null;
  storage_error: string | null;
  loop_count: number;
  total_frames_processed: number;
  total_measurements_saved: number;
  database_records: number;
  latest_metrics: Metrics | null;
};

type Measurement = {
  recorded_at: string;
  simulation_timestamp: number;
  vehicles_in_roi: number;
  congestion_score: number;
  congestion_level: string;
};

type History = {
  total_returned: number;
  measurements: Measurement[];
};

export default function SentinelPage() {
  const [status, setStatus] = useState<Status | null>(null);
  const [history, setHistory] = useState<Measurement[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [lastUpdated, setLastUpdated] = useState("");

  const refresh = useCallback(async () => {
    try {
      const [statusResponse, historyResponse] = await Promise.all([
        fetch(`${API}/api/v1/sentinel/status`, { cache: "no-store" }),
        fetch(`${API}/api/v1/sentinel/history?limit=30`, {
          cache: "no-store",
        }),
      ]);

      if (!statusResponse.ok || !historyResponse.ok) {
        throw new Error("Unable to retrieve SENTINEL data.");
      }

      const statusData: Status = await statusResponse.json();
      const historyData: History = await historyResponse.json();

      setStatus(statusData);
      setHistory(historyData.measurements ?? []);
      setError("");
      setLastUpdated(new Date().toLocaleTimeString());
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Backend connection failed."
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    refresh();
    const interval = window.setInterval(refresh, 5000);
    return () => window.clearInterval(interval);
  }, [refresh]);

  const metrics = status?.latest_metrics;
  const level = metrics?.level ?? "UNKNOWN";
  const chartData = [...history].reverse();
  const maxScore = Math.max(
    10,
    ...chartData.map((item) => item.congestion_score)
  );

  const chartPoints = chartData
    .map((item, index) => {
      const x =
        chartData.length > 1
          ? (index / (chartData.length - 1)) * 600
          : 300;
      const y = 160 - (item.congestion_score / maxScore) * 140;
      return `${x},${y}`;
    })
    .join(" ");

  return (
    <main className={styles.shell}>
      <header className={styles.header}>
        <div className={styles.brand}>
          <div className={styles.brandIcon}>
            <ShieldCheck size={23} />
          </div>
          <div>
            <strong>NEXUS / SENTINEL</strong>
            <span>TRAFFIC INTELLIGENCE</span>
          </div>
        </div>

        <Link href="/" className={styles.backLink}>
          <ArrowLeft size={16} /> NEXUS Overview
        </Link>
      </header>

      <div className={styles.content}>
        <div className={styles.heading}>
          <div>
            <div className={styles.eyebrow}>INTELLIGENCE ENGINE / 02</div>
            <h1>Traffic Monitoring</h1>
            <p>
              Continuous vehicle detection and congestion analysis.
              Kozhikode simulation environment.
            </p>
          </div>

          <button className={styles.refresh} onClick={refresh}>
            <RefreshCw size={15} /> Refresh
          </button>
        </div>

        {error && (
          <div className={styles.error}>
            <AlertTriangle size={17} />
            {error}
          </div>
        )}

        <section className={styles.statusBar}>
          <div className={styles.statusLeft}>
            <span
              className={`${styles.dot} ${
                status?.status === "RUNNING" ? styles.green : styles.red
              }`}
            />
            <strong>
              {loading ? "CONNECTING" : status?.status ?? "UNAVAILABLE"}
            </strong>
            <span className={styles.separator}>/</span>
            <span>SIMULATED CCTV SOURCE</span>
          </div>
          <span className={styles.updated}>
            Last updated: {lastUpdated || "--"}
          </span>
        </section>

        <section className={styles.metrics}>
          <Metric
            icon={<Car />}
            label="VEHICLES IN ROI"
            value={metrics?.vehicles_in_roi ?? "--"}
            detail="Currently detected"
          />
          <Metric
            icon={<Activity />}
            label="CONGESTION SCORE"
            value={
              metrics ? metrics.congestion_score.toFixed(2) : "--"
            }
            detail="0–100 scale"
          />
          <Metric
            icon={<AlertTriangle />}
            label="SLOW VEHICLES"
            value={metrics?.slow_vehicles ?? "--"}
            detail="Movement analysis"
          />
          <Metric
            icon={<Database />}
            label="DATABASE RECORDS"
            value={status?.database_records?.toLocaleString() ?? "--"}
            detail="Persisted measurements"
          />
        </section>

        <section className={styles.mainGrid}>
          <div className={styles.panel}>
            <div className={styles.panelHeading}>
              <div>
                <div className={styles.eyebrow}>CAMERA SOURCE</div>
                <h2>Traffic feed</h2>
              </div>
              <span className={styles.sourceTag}>RECORDED VIDEO</span>
            </div>

            <div className={styles.videoFeed}>
            <img
                src={`${API}/api/v1/sentinel/stream`}
                alt="SENTINEL live annotated vehicle detection stream"
                />
            </div>

            <div className={styles.videoFooter}>
              <span>Source: traffic.mp4</span>
              <span>Loop: {status?.loop_count ?? 0}</span>
            </div>
          </div>

          <div className={styles.panel}>
            <div className={styles.eyebrow}>LIVE ANALYSIS</div>
            <h2>Congestion status</h2>

            <div className={styles.congestion}>
              <div
                className={`${styles.level} ${
                  level === "HIGH"
                    ? styles.high
                    : level === "MEDIUM"
                      ? styles.medium
                      : styles.low
                }`}
              >
                {level}
              </div>
              <div className={styles.score}>
                {metrics ? metrics.congestion_score.toFixed(2) : "--"}
                <span>/ 100</span>
              </div>
            </div>

            <div className={styles.progress}>
              <div
                style={{
                  width: `${Math.min(metrics?.congestion_score ?? 0, 100)}%`,
                }}
              />
            </div>

            <div className={styles.analysisRows}>
              <Analysis label="Queue vehicles" value={metrics?.queue_vehicles ?? "--"} />
              <Analysis
                label="Average movement"
                value={
                  metrics
                    ? `${metrics.avg_motion_vehicle_lengths_per_sec.toFixed(3)} veh/s`
                    : "--"
                }
              />
              <Analysis label="Video loop" value={status?.loop_count ?? "--"} />
              <Analysis
                label="Current frame"
                value={metrics?.frame_index ?? "--"}
              />
            </div>
          </div>
        </section>

        <section className={styles.panel}>
          <div className={styles.panelHeading}>
            <div>
              <div className={styles.eyebrow}>HISTORICAL ANALYTICS</div>
              <h2>Congestion measurements</h2>
            </div>
            <span className={styles.sourceTag}>LAST 30 RECORDS</span>
          </div>

          {chartData.length > 1 ? (
            <div className={styles.chart}>
              <div className={styles.chartLabels}>
                <span>{maxScore.toFixed(1)}</span>
                <span>{(maxScore / 2).toFixed(1)}</span>
                <span>0</span>
              </div>
              <svg viewBox="0 0 600 170" preserveAspectRatio="none">
                <line x1="0" y1="20" x2="600" y2="20" />
                <line x1="0" y1="90" x2="600" y2="90" />
                <line x1="0" y1="160" x2="600" y2="160" />
                <polyline points={chartPoints} />
              </svg>
            </div>
          ) : (
            <div className={styles.empty}>
              Waiting for more measurements to draw the chart.
            </div>
          )}

          <div className={styles.chartFooter}>
            <span>Older measurements</span>
            <span>Latest measurements</span>
          </div>
        </section>

        <section className={styles.bottomGrid}>
          <div className={styles.panel}>
            <div className={styles.eyebrow}>ENGINE PERFORMANCE</div>
            <h2>Processing statistics</h2>
            <Analysis
              label="Frames processed"
              value={status?.total_frames_processed?.toLocaleString() ?? "--"}
            />
            <Analysis
              label="Measurements saved this run"
              value={status?.total_measurements_saved ?? "--"}
            />
            <Analysis
              label="Video loops completed"
              value={status?.loop_count ?? "--"}
            />
          </div>

          <div className={styles.panel}>
            <div className={styles.eyebrow}>SYSTEM HEALTH</div>
            <h2>Storage and processing</h2>
            <Analysis
              label="Engine"
              value={status?.status ?? "CHECKING"}
            />
            <Analysis
              label="Processing error"
              value={status?.error ? "ERROR" : "NONE"}
            />
            <Analysis
              label="Storage error"
              value={status?.storage_error ? "ERROR" : "NONE"}
            />
            <Analysis
              label="Database"
              value={status ? "CONNECTED" : "CHECKING"}
            />
          </div>
        </section>

        <footer className={styles.footer}>
          <span>PROJECT NEXUS · SENTINEL</span>
          <span>
            <Clock size={13} /> Automatic refresh every 5 seconds
          </span>
        </footer>
      </div>
    </main>
  );
}

function Metric({
  icon,
  label,
  value,
  detail,
}: {
  icon: React.ReactNode;
  label: string;
  value: string | number;
  detail: string;
}) {
  return (
    <div className={styles.metric}>
      <div className={styles.metricTop}>
        <span>{label}</span>
        {icon}
      </div>
      <strong>{value}</strong>
      <small>{detail}</small>
    </div>
  );
}

function Analysis({
  label,
  value,
}: {
  label: string;
  value: string | number;
}) {
  return (
    <div className={styles.analysisRow}>
      <span>{label}</span>
      <strong>{value}</strong>
    </div>
  );
}
