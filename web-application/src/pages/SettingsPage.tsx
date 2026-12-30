import { useEffect, useState } from "react";
import { Loader2, Save, Settings as SettingsIcon } from "lucide-react";
import { supabase } from "../lib/supabase";
import { useAuth } from "../auth/AuthContext";
import {
  DEFAULT_ENGINE_SETTINGS,
  type EngineSettingsValues,
} from "../types/engineSettings";
import { Button } from "../components/ui/button";
import { Input } from "../components/ui/input";
import { Label } from "../components/ui/label";
import { Switch } from "../components/ui/switch";

export function SettingsPage() {
  const { user } = useAuth();
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [savedMessage, setSavedMessage] = useState<string | null>(null);
  const [hasExistingConfig, setHasExistingConfig] = useState(false);
  const [initialPayload, setInitialPayload] =
    useState<EngineSettingsValues | null>(null);

  const [useSuggestedLayout, setUseSuggestedLayout] = useState<boolean>(
    DEFAULT_ENGINE_SETTINGS.USE_SUGGESTED_VIDEO_LAYOUT
  );
  const [allClips, setAllClips] = useState<boolean>(
    DEFAULT_ENGINE_SETTINGS.CLIPS_TO_DOWNLOAD === "All"
  );
  const [clipsCount, setClipsCount] = useState<number>(3);
  const [niche, setNiche] = useState<string>(DEFAULT_ENGINE_SETTINGS.NICHE);
  const [nicheDays, setNicheDays] = useState<number>(
    DEFAULT_ENGINE_SETTINGS.NICHE_DAYS
  );
  const [nicheLanguage, setNicheLanguage] = useState<string>(
    DEFAULT_ENGINE_SETTINGS.NICHE_LANGUAGE
  );

  useEffect(() => {
    let active = true;

    async function loadSettings() {
      if (!user) {
        setLoading(false);
        return;
      }

      setLoading(true);
      setError(null);

      const { data, error: fetchError } = await supabase
        .from("engine_settings")
        .select("settings")
        .eq("user_id", user.id)
        .maybeSingle();

      if (!active) return;

      if (fetchError) {
        setError(fetchError.message);
        setLoading(false);
        return;
      }

      const raw = (data?.settings ?? {}) as Partial<EngineSettingsValues>;
      const exists = Boolean(data);
      setHasExistingConfig(exists);

      const resolvedLayout =
        typeof raw.USE_SUGGESTED_VIDEO_LAYOUT === "boolean"
          ? raw.USE_SUGGESTED_VIDEO_LAYOUT
          : DEFAULT_ENGINE_SETTINGS.USE_SUGGESTED_VIDEO_LAYOUT;
      setUseSuggestedLayout(resolvedLayout);

      const resolvedAllClips =
        raw.CLIPS_TO_DOWNLOAD === "All" || raw.CLIPS_TO_DOWNLOAD === undefined;
      const parsedClips = Number(raw.CLIPS_TO_DOWNLOAD);
      const resolvedClipsCount =
        !resolvedAllClips && Number.isFinite(parsedClips) && parsedClips >= 1
          ? parsedClips
          : 3;
      setAllClips(resolvedAllClips);
      setClipsCount(resolvedClipsCount);

      const resolvedNiche = typeof raw.NICHE === "string" ? raw.NICHE : "";
      const resolvedNicheDays =
        typeof raw.NICHE_DAYS === "number" && raw.NICHE_DAYS >= 1
          ? raw.NICHE_DAYS
          : DEFAULT_ENGINE_SETTINGS.NICHE_DAYS;
      const resolvedNicheLanguage =
        typeof raw.NICHE_LANGUAGE === "string" && raw.NICHE_LANGUAGE.trim()
          ? raw.NICHE_LANGUAGE
          : DEFAULT_ENGINE_SETTINGS.NICHE_LANGUAGE;

      setNiche(resolvedNiche);
      setNicheDays(resolvedNicheDays);
      setNicheLanguage(resolvedNicheLanguage);

      setInitialPayload({
        USE_SUGGESTED_VIDEO_LAYOUT: resolvedLayout,
        CLIPS_TO_DOWNLOAD: resolvedAllClips ? "All" : resolvedClipsCount,
        NICHE: resolvedNiche.trim(),
        NICHE_DAYS: resolvedNicheDays,
        NICHE_LANGUAGE: resolvedNicheLanguage.trim() || "en",
      });

      setLoading(false);
    }

    loadSettings();
    return () => {
      active = false;
    };
  }, [user]);

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!user) {
      setError("You must be signed in to save settings.");
      return;
    }

    setSaving(true);
    setError(null);
    setSavedMessage(null);

    const payload: EngineSettingsValues = {
      USE_SUGGESTED_VIDEO_LAYOUT: useSuggestedLayout,
      CLIPS_TO_DOWNLOAD: allClips ? "All" : Math.max(1, Math.min(10, clipsCount)),
      NICHE: niche.trim(),
      NICHE_DAYS: Math.max(1, Math.min(365, nicheDays || 7)),
      NICHE_LANGUAGE: nicheLanguage.trim() || "en",
    };

    const { error: upsertError } = await supabase
      .from("engine_settings")
      .upsert(
        {
          user_id: user.id,
          settings: payload,
        },
        { onConflict: "user_id" }
      );

    setSaving(false);

    if (upsertError) {
      setError(upsertError.message);
      return;
    }

    setHasExistingConfig(true);
    setInitialPayload(payload);
    setSavedMessage(
      hasExistingConfig
        ? "Engine configuration updated."
        : "Engine configuration saved."
    );
  };

  const currentPayload: EngineSettingsValues = {
    USE_SUGGESTED_VIDEO_LAYOUT: useSuggestedLayout,
    CLIPS_TO_DOWNLOAD: allClips ? "All" : Math.max(1, Math.min(10, clipsCount)),
    NICHE: niche.trim(),
    NICHE_DAYS: Math.max(1, Math.min(365, nicheDays || 7)),
    NICHE_LANGUAGE: nicheLanguage.trim() || "en",
  };

  const isDirty =
    !hasExistingConfig ||
    !initialPayload ||
    JSON.stringify(currentPayload) !== JSON.stringify(initialPayload);

  if (loading) {
    return (
      <div className="mx-auto flex max-w-2xl items-center justify-center py-16 text-sm text-muted-foreground">
        <Loader2 className="mr-2 h-4 w-4 animate-spin" />
        Loading engine configuration…
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-2xl space-y-6">
      <div className="space-y-1.5">
        <h1 className="text-2xl font-semibold tracking-tight">
          Engine Configuration
        </h1>
        <p className="text-sm text-muted-foreground">
          Manage your default engine settings. These values are automatically
          loaded when creating a new job.
        </p>
      </div>

      <form
        onSubmit={handleSave}
        className="space-y-6 rounded-xl border bg-card p-6 shadow-sm"
      >
        <div className="flex items-center justify-between gap-4 rounded-lg border bg-muted/30 p-4">
          <div className="space-y-0.5">
            <Label htmlFor="use-suggested-layout" className="text-sm font-medium">
              Use Suggested Video Layout
            </Label>
            <p className="text-xs text-muted-foreground">
              Automatically pick video-type suggested layouts for framing
              (<code className="text-xs">USE_SUGGESTED_VIDEO_LAYOUT</code>).
            </p>
          </div>
          <Switch
            id="use-suggested-layout"
            checked={useSuggestedLayout}
            onCheckedChange={setUseSuggestedLayout}
          />
        </div>

        <div className="space-y-3 rounded-lg border bg-muted/30 p-4">
          <div className="flex items-center justify-between gap-4">
            <div className="space-y-0.5">
              <Label htmlFor="all-clips-toggle" className="text-sm font-medium">
                Download All Clips
              </Label>
              <p className="text-xs text-muted-foreground">
                Process all detected clips instead of a fixed limit
                (<code className="text-xs">CLIPS_TO_DOWNLOAD</code>).
              </p>
            </div>
            <Switch
              id="all-clips-toggle"
              checked={allClips}
              onCheckedChange={setAllClips}
            />
          </div>

          {!allClips && (
            <div className="space-y-1.5 pt-2">
              <Label htmlFor="clips-count">Default Number of Clips</Label>
              <Input
                id="clips-count"
                type="number"
                min={1}
                max={10}
                value={clipsCount}
                onChange={(e) =>
                  setClipsCount(Math.max(1, parseInt(e.target.value || "1", 10)))
                }
              />
            </div>
          )}
        </div>

        <div className="space-y-4">
          <div className="space-y-1.5">
            <Label htmlFor="default-niche">Default Niche</Label>
            <Input
              id="default-niche"
              placeholder="e.g. tech podcasts, fitness, finance"
              value={niche}
              onChange={(e) => setNiche(e.target.value)}
            />
            <p className="text-xs text-muted-foreground">
              Default topic for Niche Discovery mode (
              <code className="text-xs">NICHE</code>).
            </p>
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-1.5">
              <Label htmlFor="niche-days">Default Lookback Days</Label>
              <Input
                id="niche-days"
                type="number"
                min={1}
                max={365}
                value={nicheDays}
                onChange={(e) =>
                  setNicheDays(Math.max(1, parseInt(e.target.value || "7", 10)))
                }
              />
              <p className="text-xs text-muted-foreground">
                <code className="text-xs">NICHE_DAYS</code> (1–365).
              </p>
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="niche-language">Default Language</Label>
              <Input
                id="niche-language"
                placeholder="en"
                value={nicheLanguage}
                onChange={(e) => setNicheLanguage(e.target.value)}
              />
              <p className="text-xs text-muted-foreground">
                <code className="text-xs">NICHE_LANGUAGE</code> (e.g. en, es, hi).
              </p>
            </div>
          </div>
        </div>

        {error && (
          <div className="rounded-lg border border-destructive/30 bg-destructive/10 px-4 py-3 text-sm text-destructive">
            {error}
          </div>
        )}

        {savedMessage && (
          <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-4 py-3 text-sm text-emerald-600 dark:text-emerald-400">
            {savedMessage}
          </div>
        )}

        <div className="flex justify-end">
          <Button type="submit" disabled={saving || !isDirty}>
            {saving ? (
              <>
                <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                {hasExistingConfig ? "Updating…" : "Saving…"}
              </>
            ) : (
              <>
                <Save className="mr-2 h-4 w-4" />
                {hasExistingConfig ? "Update Configuration" : "Save Configuration"}
              </>
            )}
          </Button>
        </div>
      </form>
    </div>
  );
}
