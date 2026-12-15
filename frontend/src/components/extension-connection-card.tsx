"use client";

import { Check, Copy, KeyRound, Plus, Puzzle, RefreshCw, ShieldOff } from "lucide-react";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  apiClient,
  extractApiError,
  type ExtensionTokenPublic,
} from "@/lib/api-client";
import { formatTimestampIst } from "@/lib/job-format";

export function ExtensionConnectionCard() {
  const [tokens, setTokens] = useState<ExtensionTokenPublic[]>([]);
  const [maxTokens, setMaxTokens] = useState<number>(5);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [label, setLabel] = useState("Chrome Extension");
  const [enableApplyKit, setEnableApplyKit] = useState(false);
  const [expiresDays, setExpiresDays] = useState<30 | 90>(90);
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);
  const [revealedToken, setRevealedToken] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [revokingId, setRevokingId] = useState<string | null>(null);

  const fetchTokens = useCallback(async () => {
    const { data, error, response } = await apiClient.GET("/api/v1/extension-tokens");
    setLoading(false);
    if (error || !response.ok || !data) {
      setLoadError(extractApiError(error, response.status).message);
      return;
    }
    setLoadError(null);
    setTokens(data.items);
    setMaxTokens(data.max_active_tokens);
  }, []);

  useEffect(() => {
    let active = true;
    void apiClient.GET("/api/v1/extension-tokens").then(({ data, error, response }) => {
      if (!active) return;
      setLoading(false);
      if (error || !response.ok || !data) {
        setLoadError(extractApiError(error, response.status).message);
        return;
      }
      setLoadError(null);
      setTokens(data.items);
      setMaxTokens(data.max_active_tokens);
    });
    return () => {
      active = false;
    };
  }, []);

  async function handleCreateToken(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const cleaned = label.trim() || "Chrome Extension";
    setCreating(true);
    setCreateError(null);

    const scopes: ("capture:write" | "apply:read" | "apply:confirm")[] = enableApplyKit
      ? ["capture:write", "apply:read", "apply:confirm"]
      : ["capture:write"];
    const chosenExpiry: 30 | 90 = enableApplyKit ? expiresDays : 90;

    const { data, error, response } = await apiClient.POST("/api/v1/extension-tokens", {
      body: { name: cleaned, scopes, expires_days: chosenExpiry },
    });
    setCreating(false);

    if (error || !response.ok || !data) {
      setCreateError(extractApiError(error, response.status).message);
      return;
    }

    setRevealedToken(data.raw_token);
    setCopied(false);
    setTokens((prev) => [data.token, ...prev]);
    toast.success("Extension token created. Copy it once into the Chrome extension.");
  }

  async function handleRevoke(tokenId: string) {
    setRevokingId(tokenId);
    const { data, error, response } = await apiClient.DELETE(
      "/api/v1/extension-tokens/{token_id}",
      { params: { path: { token_id: tokenId } } },
    );
    setRevokingId(null);

    if (error || !response.ok || !data) {
      toast.error(extractApiError(error, response.status).message);
      return;
    }

    setTokens((prev) => prev.map((item) => (item.id === tokenId ? data : item)));
    toast.success("Extension token revoked.");
  }

  async function handleCopy() {
    if (!revealedToken) return;
    try {
      await navigator.clipboard.writeText(revealedToken);
      setCopied(true);
      toast.success("Token copied to clipboard.");
    } catch {
      toast.error("Copy failed. Select and copy the token manually.");
    }
  }

  const activeCount = tokens.filter((t) => t.is_active).length;

  return (
    <Card data-testid="extension-connection-card">
      <CardHeader>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Puzzle className="h-5 w-5 text-accent" strokeWidth={1.75} aria-hidden="true" />
            <CardTitle as="h2" className="text-[18px]">Chrome extension connection</CardTitle>
          </div>
          <Badge variant={activeCount > 0 ? "success" : "neutral"}>
            {activeCount > 0 ? `${activeCount} active` : "Not connected"}
          </Badge>
        </div>
        <CardDescription>
          Generate a scoped bearer token for the GetSwydd Chrome extension. Defaults to capture-only (
          <span className="font-mono">capture:write</span>, 90 days); optionally enable{" "}
          <span className="font-mono">apply:read</span> &amp;{" "}
          <span className="font-mono">apply:confirm</span> (30 days default) for Apply Kit autofill.
        </CardDescription>
      </CardHeader>

      <CardContent className="space-y-5">
        <form onSubmit={handleCreateToken} className="space-y-3">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-end">
            <div className="flex-1 space-y-1.5">
              <label htmlFor="ext-token-label" className="block text-[14px] font-medium text-text">
                Device label
              </label>
              <Input
                id="ext-token-label"
                name="token_name"
                type="text"
                minLength={2}
                maxLength={80}
                value={label}
                onChange={(e) => setLabel(e.target.value)}
                placeholder="Chrome Extension"
              />
            </div>
            <Button
              type="submit"
              disabled={creating || activeCount >= maxTokens}
              className="min-h-[44px] shrink-0"
            >
              <Plus className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
              {creating ? "Creating..." : "Create extension token"}
            </Button>
          </div>

          <div className="min-w-0 rounded-[8px] border border-border bg-surface-muted/60 p-3 space-y-2.5">
            <label className="flex min-w-0 items-start gap-2.5 text-[13px] text-text cursor-pointer">
              <input
                type="checkbox"
                checked={enableApplyKit}
                onChange={(e) => {
                  const checked = e.target.checked;
                  setEnableApplyKit(checked);
                  setExpiresDays(checked ? 30 : 90);
                }}
                className="mt-0.5 h-4 w-4 shrink-0 rounded border-border"
                data-testid="toggle-apply-kit-scopes"
              />
              <span className="min-w-0 break-words">
                <span className="font-medium">Enable Apply Kit autofill scopes</span>{" "}
                <span className="text-text-muted">
                  (<span className="font-mono">apply:read</span> &amp;{" "}
                  <span className="font-mono">apply:confirm</span>) — allows filling approved
                  Greenhouse, Lever &amp; Unstop application forms into volatile extension RAM.
                </span>
              </span>
            </label>

            {enableApplyKit ? (
              <div className="flex min-w-0 flex-wrap items-center gap-2 sm:pl-6 text-[12px] text-text-muted">
                <label htmlFor="ext-token-expiry" className="font-medium text-text">
                  Token lifetime:
                </label>
                <select
                  id="ext-token-expiry"
                  data-testid="apply-kit-expiry-select"
                  value={expiresDays}
                  onChange={(e) => setExpiresDays(Number(e.target.value) === 90 ? 90 : 30)}
                  className="h-9 w-full max-w-full sm:w-auto rounded-[8px] border border-border bg-surface px-2.5 text-[13px] text-text"
                >
                  <option value={30}>30 days (Apply Kit default)</option>
                  <option value={90}>90 days (extended)</option>
                </select>
              </div>
            ) : (
              <p className="sm:pl-6 text-[12px] text-text-muted">
                Capture-only tokens default to <span className="font-mono">capture:write</span> (90 days).
              </p>
            )}
          </div>
        </form>

        {activeCount >= maxTokens ? (
          <p className="text-[12px] text-text-muted">
            Maximum of {maxTokens} active tokens reached. Revoke an unused token to create another.
          </p>
        ) : null}

        {createError ? (
          <p role="alert" className="rounded-[8px] bg-danger-soft px-3 py-2 text-[14px] text-danger-text">
            {createError}
          </p>
        ) : null}

        {revealedToken ? (
          <div
            data-testid="extension-token-reveal"
            className="space-y-3 rounded-[10px] border border-border bg-surface-muted p-4"
          >
            <div className="flex items-start justify-between gap-3">
              <div className="space-y-1">
                <p className="text-[14px] font-semibold text-text">
                  Copy your extension token now
                </p>
                <p className="text-[12px] text-text-muted">
                  Shown only once. Paste it into the GetSwydd Chrome extension popup to connect.
                </p>
              </div>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => setRevealedToken(null)}
                className="min-h-[36px]"
              >
                Dismiss
              </Button>
            </div>

            <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
              <code className="flex-1 break-all rounded-[8px] border border-border bg-surface px-3 py-2 font-mono text-[12px] text-text">
                {revealedToken}
              </code>
              <Button
                type="button"
                variant="outline"
                onClick={handleCopy}
                className="min-h-[44px] shrink-0"
              >
                {copied ? (
                  <>
                    <Check className="h-4 w-4 text-success-text" aria-hidden="true" />
                    <span>Copied</span>
                  </>
                ) : (
                  <>
                    <Copy className="h-4 w-4" aria-hidden="true" />
                    <span>Copy token</span>
                  </>
                )}
              </Button>
            </div>
          </div>
        ) : null}

        <div className="space-y-2">
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-[14px] font-semibold text-text">Issued tokens</h3>
            <span className="text-[12px] text-text-muted">
              {activeCount} / {maxTokens} active
            </span>
          </div>

          {loading ? (
            <div className="space-y-2" aria-label="Loading extension tokens">
              <div className="h-14 animate-pulse rounded-[8px] bg-surface-muted" />
            </div>
          ) : loadError ? (
            <div
              role="alert"
              className="flex flex-wrap items-center justify-between gap-3 rounded-[8px] bg-danger-soft px-3 py-2.5 text-[14px] text-danger-text"
            >
              <span>{loadError}</span>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => {
                  setLoading(true);
                  setLoadError(null);
                  void fetchTokens();
                }}
                className="min-h-[36px]"
              >
                <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
                Retry
              </Button>
            </div>
          ) : tokens.length === 0 ? (
            <p className="rounded-[8px] border border-dashed border-border px-3 py-4 text-[14px] text-text-muted">
              No extension tokens issued yet. Create one above to save openings from any tab you are
              viewing.
            </p>
          ) : (
            <ul className="divide-y divide-border rounded-[8px] border border-border">
              {tokens.map((tok) => (
                <li
                  key={tok.id}
                  data-testid={`extension-token-row-${tok.id}`}
                  className="flex flex-col justify-between gap-3 p-3 sm:flex-row sm:items-center"
                >
                  <div className="min-w-0 space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <KeyRound className="h-4 w-4 shrink-0 text-text-muted" aria-hidden="true" />
                      <span className="font-medium text-text">{tok.name}</span>
                      <code className="rounded bg-surface-muted px-1.5 py-0.5 font-mono text-[12px] text-text-muted">
                        {tok.token_prefix}...
                      </code>
                      <Badge variant={tok.is_active ? "success" : "neutral"}>
                        {tok.revoked_at ? "Revoked" : tok.is_active ? "Active" : "Expired"}
                      </Badge>
                    </div>
                    <p className="text-[12px] text-text-muted">
                      Scope: <span className="font-mono">{tok.scopes.join(", ")}</span> · Created{" "}
                      {formatTimestampIst(tok.created_at)}
                      {tok.last_used_at
                        ? ` · Last used ${formatTimestampIst(tok.last_used_at)}`
                        : " · Never used"}
                    </p>
                  </div>

                  {tok.is_active ? (
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      disabled={revokingId === tok.id}
                      aria-label={`Disconnect & revoke ${tok.name}`}
                      onClick={() => void handleRevoke(tok.id)}
                      className="min-h-[44px] self-start text-danger-text hover:bg-danger-soft sm:min-h-[36px] sm:self-center"
                    >
                      <ShieldOff className="h-4 w-4" aria-hidden="true" />
                      <span>{revokingId === tok.id ? "Revoking..." : "Disconnect & revoke"}</span>
                    </Button>
                  ) : null}
                </li>
              ))}
            </ul>
          )}
        </div>
      </CardContent>
    </Card>
  );
}
