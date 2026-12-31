import { useEffect, useState, type FormEvent } from "react";
import {
  CheckCircle2,
  Download,
  KeyRound,
  Loader2,
  RefreshCw,
  Settings,
  ShieldCheck,
  Trash2,
  X,
} from "lucide-react";
import { native, rpc } from "./bridge";

type SettingsState = {
  runNumber?: number;
  repo: string;
  source: "actions" | "releases";
  workflow: string;
  branch: string;
  artifactName: string;
  hasToken: boolean;
  tokenHint: string | null;
  currentVersion: string;
  currentCommit: string;
  currentShortCommit: string;
};

type UpdateCheckResult = {
  source: "actions" | "releases";
  updateAvailable: boolean;
  requiresTokenForDownload: boolean;
  hasToken: boolean;
  currentVersion: string;
  currentShortCommit: string;
  latestLabel: string;
  commitSha?: string;
  shortSha?: string;
  tagName?: string;
  summary: string;
  publishedAt: string;
  artifactName: string;
  sizeBytes: number;
  downloadUrl: string;
  expectedSha256?: string | null;
  isZip: boolean;
  htmlUrl: string;
};

type InstallResult = {
  installerPath: string;
  sha256: string;
  bytes: number;
  launched: boolean;
};

type Props = {
  onClose: () => void;
  notify: (msg: string) => void;
};

function formatBytes(bytes: number): string {
  if (!bytes || bytes <= 0) return "—";
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  if (bytes >= 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${bytes} B`;
}

export function SettingsModal({ onClose, notify }: Props) {
  const [settings, setSettings] = useState<SettingsState | null>(null);
  const [repo, setRepo] = useState("laithsoub/Graphy");
  const [source, setSource] = useState<"actions" | "releases">("actions");
  const [workflow, setWorkflow] = useState("desktop.yml");
  const [branch, setBranch] = useState("main");
  const [artifactName, setArtifactName] = useState("Graphy-Windows-x64");
  const [tokenInput, setTokenInput] = useState("");
  const [saving, setSaving] = useState(false);
  const [checking, setChecking] = useState(false);
  const [installing, setInstalling] = useState(false);
  const [updateInfo, setUpdateInfo] = useState<UpdateCheckResult | null>(null);
  const [installInfo, setInstallInfo] = useState<InstallResult | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    rpc<SettingsState>({ op: "getSettings" })
      .then((s) => {
        setSettings(s);
        setRepo(s.repo);
        setSource(s.source);
        setWorkflow(s.workflow);
        setBranch(s.branch);
        setArtifactName(s.artifactName);
      })
      .catch((e) => setError(String(e)));
  }, []);

  useEffect(() => {
    setUpdateInfo(null);
    setInstallInfo(null);
  }, [repo, workflow, source, branch, artifactName, tokenInput]);
  async function save(e?: FormEvent) {
    setUpdateInfo(null);
    setInstallInfo(null);
    e?.preventDefault();
    setError("");
    setSaving(true);
    try {
      const updated = await rpc<SettingsState>({
        op: "saveSettings",
        repo,
        source,
        workflow,
        branch,
        artifactName,
        ...(tokenInput.trim() ? { token: tokenInput.trim() } : {}),
      });
      setSettings(updated);
      setTokenInput("");
      notify("Settings saved locally");
      return true;
    } catch (err) {
      setError(String(err));
      return false;
    } finally {
      setSaving(false);
    }
  }

  async function clearToken() {
    setError("");
    try {
      const updated = await rpc<SettingsState>({
        op: "saveSettings",
        clearToken: true,
      });
      setSettings(updated);
      setTokenInput("");
      setUpdateInfo(null);
      setInstallInfo(null);
      notify("Stored GitHub token removed");
    } catch (err) {
      setError(String(err));
    }
  }

  async function checkUpdates() {
    setError("");
    setInstallInfo(null);
    const ok = await save();
    if (!ok) return;
    setChecking(true);
    try {
      const info = await rpc<UpdateCheckResult>({ op: "checkUpdate" });
      setUpdateInfo(info);
    } catch (err) {
      setError(String(err));
    } finally {
      setChecking(false);
    }
  }

  async function downloadAndInstall(launch: boolean) {
    if (!updateInfo) return;
    setError("");
    setInstalling(true);
    try {
      const res = await rpc<InstallResult>({
        op: "installUpdate",
        downloadUrl: updateInfo.downloadUrl,
        expectedName: updateInfo.artifactName,
        expectedSha256: updateInfo.expectedSha256 ?? undefined,
        isZip: updateInfo.isZip,
        launch,
      });
      setInstallInfo(res);
      notify(
        res.launched
          ? "Installer launched — follow the setup wizard to complete the update."
          : "Update installer downloaded and SHA-256 verified.",
      );
    } catch (err) {
      setError(String(err));
    } finally {
      setInstalling(false);
    }
  }

  return (
    <div
      className="shade"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <form
        className="settingsForm"
        role="dialog"
        aria-modal="true"
        aria-label="Settings and updates"
        onSubmit={save}
      >
        <div className="flex items-center">
          <h2 className="flex items-center gap-2">
            <Settings />
            Settings &amp; Updates
          </h2>
          <button
            className="ml-auto"
            type="button"
            aria-label="Close"
            onClick={onClose}
          >
            <X />
          </button>
        </div>

        <div className="versionBanner">
          <div>
            <strong>Graphy {settings?.currentVersion ?? "0.7.1"}</strong>
            <span>
              {" "}
              {settings?.runNumber && (
                <span>Build #{settings.runNumber} · </span>
              )}
              <code>{settings?.currentShortCommit ?? "…"}</code>
            </span>
          </div>
          <span className="badge clean">Windows x64</span>
        </div>

        {!native && (
          <div className="callout info">
            <ShieldCheck />
            <div>
              GitHub update checks and Windows DPAPI token storage run in the
              native Windows desktop app. Tokens are never saved inside
              `.graphy` project files.
            </div>
          </div>
        )}

        <div className="flex gap-3">
          <label>
            GitHub repository
            <input
              required
              value={repo}
              onChange={(e) => setRepo(e.target.value)}
              placeholder="owner/repo"
            />
          </label>
          <label>
            Update channel
            <select
              value={source}
              onChange={(e) =>
                setSource(e.target.value as "actions" | "releases")
              }
            >
              <option value="actions">Latest Windows CI build (Actions)</option>
              <option value="releases">Latest GitHub Release</option>
            </select>
          </label>
        </div>

        {source === "actions" && (
          <div className="flex gap-3">
            <label>
              Workflow file
              <input
                required
                value={workflow}
                onChange={(e) => setWorkflow(e.target.value)}
              />
            </label>
            <label>
              Branch
              <input
                required
                value={branch}
                onChange={(e) => setBranch(e.target.value)}
              />
            </label>
            <label>
              Artifact name
              <input
                required
                value={artifactName}
                onChange={(e) => setArtifactName(e.target.value)}
              />
            </label>
          </div>
        )}

        <div className="tokenBox">
          <label>
            <span className="flex items-center gap-2">
              <KeyRound />
              GitHub fine-grained Personal Access Token
            </span>
            <input
              type="password"
              autoComplete="off"
              value={tokenInput}
              onChange={(e) => setTokenInput(e.target.value)}
              placeholder={
                settings?.hasToken
                  ? `Saved locally (${settings.tokenHint ?? "encrypted"}) — paste to replace`
                  : "github_pat_…"
              }
            />
          </label>
          <p>
            <strong>Required repository permissions:</strong> Repository access
            to <code>{repo}</code> with <strong>Actions: Read-only</strong>,{" "}
            <strong>Contents: Read-only</strong>, and{" "}
            <strong>Metadata: Read-only</strong>. Encrypted locally with Windows
            DPAPI in your user app config folder (never stored in `.graphy`
            files and never forwarded to download CDN redirects).
          </p>
          <div className="flex items-center gap-2">
            <button type="submit" disabled={saving || !native}>
              {saving ? <Loader2 className="spin" /> : <ShieldCheck />}
              Save settings
            </button>
            {settings?.hasToken && (
              <button
                type="button"
                className="dangerGhost"
                onClick={() => void clearToken()}
              >
                <Trash2 />
                Clear saved token
              </button>
            )}
            <button
              type="button"
              className="primary ml-auto"
              disabled={checking || !native}
              onClick={() => void checkUpdates()}
            >
              {checking ? <Loader2 className="spin" /> : <RefreshCw />}
              Check for updates
            </button>
          </div>
        </div>

        {error && (
          <div className="callout error">
            <div>{error}</div>
          </div>
        )}

        {updateInfo && (
          <div className="updateCard">
            <div className="flex items-center gap-2">
              <CheckCircle2 />
              <strong>{updateInfo.latestLabel}</strong>
              <span
                className={
                  updateInfo.updateAvailable
                    ? "badge stale ml-auto"
                    : "badge clean ml-auto"
                }
              >
                {updateInfo.updateAvailable
                  ? "Update available"
                  : "No newer successful build"}
              </span>
            </div>
            {updateInfo.summary && <p>{updateInfo.summary}</p>}
            <div className="updateMeta">
              <span>Artifact: {updateInfo.artifactName}</span>
              <span>Size: {formatBytes(updateInfo.sizeBytes)}</span>
              {updateInfo.publishedAt && (
                <span>
                  Built: {new Date(updateInfo.publishedAt).toLocaleString()}
                </span>
              )}
            </div>
            {updateInfo.requiresTokenForDownload && !updateInfo.hasToken && (
              <p>Add an Actions read token above to download this build.</p>
            )}
            {updateInfo.updateAvailable &&
              (!updateInfo.requiresTokenForDownload || updateInfo.hasToken) && (
                <div className="flex items-center gap-2 mt-2">
                  <button
                    type="button"
                    className="primary"
                    disabled={installing}
                    onClick={() => void downloadAndInstall(true)}
                  >
                    {installing ? <Loader2 className="spin" /> : <Download />}
                    Download &amp; run installer
                  </button>
                  <button
                    type="button"
                    disabled={installing}
                    onClick={() => void downloadAndInstall(false)}
                  >
                    Download only
                  </button>
                </div>
              )}
          </div>
        )}

        {installInfo && (
          <div className="callout info">
            <ShieldCheck />
            <div>
              <strong>Installer verified</strong>
              <p>
                Path: <code>{installInfo.installerPath}</code>
                <br />
                SHA-256: <code>{installInfo.sha256.slice(0, 24)}…</code>
              </p>
            </div>
          </div>
        )}

        {native && <PrismSettings />}
        <div className="actions flex justify-end gap-2">
          <button type="button" onClick={onClose}>
            Done
          </button>
        </div>
      </form>
    </div>
  );
}

function PrismSettings() {
  const key = "graphy.prismClass";
  const [id, setId] = useState(() => localStorage.getItem(key) ?? "");
  const [manual, setManual] = useState(Boolean(id));
  const [message, report] = useState("");
  async function detect() {
    const clsid = manual ? id.trim().replace(/^\{([\da-f-]+)\}$/i, "$1") : "";
    if (manual && !/^[\da-f]{8}-(?:[\da-f]{4}-){3}[\da-f]{12}$/i.test(clsid)) {
      report("Enter a valid CLSID, with or without braces.");
      return;
    }
    try {
      report("Checking local registration…");
      const info = await rpc<string>({
        op: "tableTool",
        task: "detect",
        clsid,
      });
      localStorage.setItem(key, clsid);
      report(info);
    } catch (e) {
      report(String(e));
    }
  }
  return (
    <details className="tokenBox">
      <summary className="cursor-pointer">GraphPad Prism registration</summary>
      <p>
        Check which document server Windows can find. This diagnostic does not
        enable editable Office objects. Office transfer currently sends a vector
        picture.
      </p>
      <label className="checkRow">
        <input
          type="checkbox"
          checked={manual}
          onChange={(e) => {
            setManual(e.target.checked);
            report("");
          }}
        />{" "}
        Check a specific Prism CLSID
      </label>
      {manual && (
        <label>
          Prism CLSID
          <input
            value={id}
            onChange={(e) => {
              setId(e.target.value);
              report("");
            }}
          />
        </label>
      )}
      <button type="button" onClick={detect}>
        {manual ? "Save and check CLSID" : "Save and detect automatically"}
      </button>
      <p role="status">{message}</p>
    </details>
  );
}
