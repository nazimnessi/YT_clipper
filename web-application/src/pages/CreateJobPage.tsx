import { useEffect, useState } from "react";
import { useForm, Controller } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { Link, useNavigate } from "react-router-dom";
import { ArrowLeft, CalendarClock, Loader2, Repeat, Sparkles, Youtube } from "lucide-react";
import { supabase } from "../lib/supabase";
import { useAuth } from "../auth/AuthContext";
import {
  DEFAULT_ENGINE_SETTINGS,
  type EngineSettingsValues,
  type JobConfigSnapshot,
  type RecurrenceConfig,
  type RecurrenceFrequency,
} from "../types/engineSettings";
import { Button } from "../components/ui/button";
import { Input } from "../components/ui/input";
import { Label } from "../components/ui/label";
import { Switch } from "../components/ui/switch";
import { DateTimePicker } from "../components/DateTimePicker";

function isValidYouTubeUrl(value: string): boolean {
  try {
    const url = new URL(value.trim());
    if (url.protocol !== "http:" && url.protocol !== "https:") {
      return false;
    }
    const host = url.hostname.replace(/^www\./, "").toLowerCase();
    if (host === "youtu.be") {
      return url.pathname.length > 1;
    }
    if (host === "youtube.com" || host === "m.youtube.com") {
      if (url.pathname === "/watch") {
        return Boolean(url.searchParams.get("v"));
      }
      return (
        url.pathname.startsWith("/shorts/") ||
        url.pathname.startsWith("/live/") ||
        url.pathname.startsWith("/embed/")
      );
    }
    return false;
  } catch {
    return false;
  }
}

const WEEKDAY_OPTIONS: { value: number; label: string }[] = [
  { value: 1, label: "Mon" },
  { value: 2, label: "Tue" },
  { value: 3, label: "Wed" },
  { value: 4, label: "Thu" },
  { value: 5, label: "Fri" },
  { value: 6, label: "Sat" },
  { value: 7, label: "Sun" },
];

const FREQUENCY_LABELS: Record<RecurrenceFrequency, string> = {
  hourly: "Hourly",
  daily: "Daily",
  weekly: "Weekly",
  weekdays: "Selected weekdays",
  monthly: "Monthly",
};

const COMMON_TIMEZONES = Array.from(
  new Set([
    Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC",
    "UTC",
    "America/New_York",
    "America/Chicago",
    "America/Denver",
    "America/Los_Angeles",
    "Europe/London",
    "Europe/Berlin",
    "Asia/Kolkata",
    "Asia/Singapore",
    "Asia/Tokyo",
    "Australia/Sydney",
  ])
);

function getDefaultScheduledAt(): string {
  const d = new Date(Date.now() + 60 * 60 * 1000);
  d.setSeconds(0, 0);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

const createJobSchema = z
  .object({
    source_type: z.enum(["url", "niche"]),
    video_url: z.string().trim().optional(),
    niche: z.string().trim().optional(),
    niche_days: z.coerce.number().int().min(1).max(365).default(7),
    niche_language: z.string().trim().min(1).default("en"),
    clips: z.coerce.number().int().min(1).max(10).default(3),
    all_clips: z.boolean().default(false),
    min_sec: z.coerce.number().min(5).max(180).default(20),
    max_sec: z.coerce.number().min(5).max(180).default(59),
    upload_to_youtube: z.boolean().default(false),
    privacy: z.enum(["private", "unlisted", "public"]).default("private"),
    schedule_mode: z.enum(["now", "once", "recurring"]).default("now"),
    scheduled_at: z.string().optional(),
    recurrence_frequency: z
      .enum(["hourly", "daily", "weekly", "weekdays", "monthly"])
      .default("daily"),
    recurrence_interval: z.coerce.number().int().min(1).max(365).default(1),
    recurrence_weekdays: z.array(z.number().int().min(1).max(7)).default([1, 3, 5]),
    recurrence_timezone: z
      .string()
      .default(Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC"),
  })
  .superRefine((data, ctx) => {
    if (data.source_type === "url") {
      if (!data.video_url || !isValidYouTubeUrl(data.video_url)) {
        ctx.addIssue({
          code: z.ZodIssueCode.custom,
          path: ["video_url"],
          message:
            "Enter a valid YouTube video URL (e.g. https://www.youtube.com/watch?v=...).",
        });
      }
      if (data.schedule_mode === "recurring") {
        ctx.addIssue({
          code: z.ZodIssueCode.custom,
          path: ["schedule_mode"],
          message: "Recurring schedules are only supported for Niche Discovery jobs.",
        });
      }
    } else if (!data.niche || data.niche.trim().length === 0) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        path: ["niche"],
        message: "Niche topic is required in Niche Discovery mode.",
      });
    }

    if (data.min_sec >= data.max_sec) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        path: ["max_sec"],
        message: "Maximum duration must be greater than minimum duration.",
      });
    }

    if (data.schedule_mode === "once" || data.schedule_mode === "recurring") {
      if (!data.scheduled_at) {
        ctx.addIssue({
          code: z.ZodIssueCode.custom,
          path: ["scheduled_at"],
          message: "Please select a future date and time.",
        });
      } else {
        const dt = new Date(data.scheduled_at);
        if (Number.isNaN(dt.getTime()) || dt.getTime() <= Date.now()) {
          ctx.addIssue({
            code: z.ZodIssueCode.custom,
            path: ["scheduled_at"],
            message: "Scheduled date and time must be in the future.",
          });
        }
      }
    }

    if (
      data.schedule_mode === "recurring" &&
      data.recurrence_frequency === "weekdays" &&
      (!data.recurrence_weekdays || data.recurrence_weekdays.length === 0)
    ) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        path: ["recurrence_weekdays"],
        message: "Select at least one weekday.",
      });
    }
  });

type CreateJobFormValues = z.infer<typeof createJobSchema>;

export function CreateJobPage() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [loadingDefaults, setLoadingDefaults] = useState(true);
  const [useSuggestedLayout, setUseSuggestedLayout] = useState<boolean>(
    DEFAULT_ENGINE_SETTINGS.USE_SUGGESTED_VIDEO_LAYOUT
  );

  const {
    register,
    control,
    watch,
    reset,
    setValue,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm<CreateJobFormValues>({
    resolver: zodResolver(createJobSchema),
    defaultValues: {
      source_type: "url",
      video_url: "",
      niche: "",
      niche_days: 7,
      niche_language: "en",
      clips: 3,
      all_clips: false,
      min_sec: 20,
      max_sec: 59,
      upload_to_youtube: true,
      privacy: "public",
      schedule_mode: "now",
      scheduled_at: getDefaultScheduledAt(),
      recurrence_frequency: "daily",
      recurrence_interval: 1,
      recurrence_weekdays: [1, 3, 5],
      recurrence_timezone:
        Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC",
    },
  });

  const sourceType = watch("source_type");
  const allClips = watch("all_clips");
  const uploadToYoutube = watch("upload_to_youtube");
  const scheduleMode = watch("schedule_mode");
  const recurrenceFrequency = watch("recurrence_frequency");
  const recurrenceWeekdays = watch("recurrence_weekdays");

  useEffect(() => {
    if (sourceType === "url" && scheduleMode === "recurring") {
      setValue("schedule_mode", "now");
    }
  }, [sourceType, scheduleMode, setValue]);

  useEffect(() => {
    let active = true;

    async function loadUserDefaults() {
      if (!user) {
        setLoadingDefaults(false);
        return;
      }

      const { data } = await supabase
        .from("engine_settings")
        .select("settings")
        .eq("user_id", user.id)
        .maybeSingle();

      if (!active) return;

      const raw = (data?.settings ?? {}) as Partial<EngineSettingsValues>;

      const suggestedLayout =
        typeof raw.USE_SUGGESTED_VIDEO_LAYOUT === "boolean"
          ? raw.USE_SUGGESTED_VIDEO_LAYOUT
          : DEFAULT_ENGINE_SETTINGS.USE_SUGGESTED_VIDEO_LAYOUT;
      setUseSuggestedLayout(suggestedLayout);

      const isAll = raw.CLIPS_TO_DOWNLOAD === "All";
      const clipsNum =
        typeof raw.CLIPS_TO_DOWNLOAD === "number" && raw.CLIPS_TO_DOWNLOAD >= 1
          ? Math.min(10, raw.CLIPS_TO_DOWNLOAD)
          : 3;

      reset({
        source_type: "url",
        video_url: "",
        niche: typeof raw.NICHE === "string" ? raw.NICHE : "",
        niche_days:
          typeof raw.NICHE_DAYS === "number" && raw.NICHE_DAYS >= 1
            ? raw.NICHE_DAYS
            : 7,
        niche_language:
          typeof raw.NICHE_LANGUAGE === "string" && raw.NICHE_LANGUAGE.trim()
            ? raw.NICHE_LANGUAGE
            : "en",
        clips: clipsNum,
        all_clips: isAll,
        min_sec: 20,
        max_sec: 59,
        upload_to_youtube: true,
        privacy: "public",
      });

      setLoadingDefaults(false);
    }

    loadUserDefaults();
    return () => {
      active = false;
    };
  }, [user, reset]);

  const onSubmit = async (values: CreateJobFormValues) => {
    if (!user) {
      setSubmitError("You must be signed in to create a job.");
      return;
    }

    setSubmitError(null);

    const jobConfig: JobConfigSnapshot = {
      source_type: values.source_type,
      video_url:
        values.source_type === "url" ? values.video_url?.trim() || null : null,
      niche:
        values.source_type === "niche" ? values.niche?.trim() || null : null,
      niche_days: values.niche_days,
      niche_language: values.niche_language.trim() || "en",
      clips: values.clips,
      all_clips: values.all_clips,
      min_sec: values.min_sec,
      max_sec: values.max_sec,
      use_suggested_video_layout: useSuggestedLayout,
      upload_to_youtube: values.upload_to_youtube,
      privacy: values.privacy,
    };

    const isScheduled =
      values.schedule_mode === "once" || values.schedule_mode === "recurring";
    const scheduledAtIso =
      isScheduled && values.scheduled_at
        ? new Date(values.scheduled_at).toISOString()
        : null;

    if (values.schedule_mode === "recurring" && values.source_type === "niche") {
      const recurrence: RecurrenceConfig = {
        id: crypto.randomUUID(),
        frequency: values.recurrence_frequency,
        interval:
          values.recurrence_frequency === "weekdays"
            ? 1
            : values.recurrence_interval,
        ...(values.recurrence_frequency === "weekdays"
          ? { weekdays: [...values.recurrence_weekdays].sort((a, b) => a - b) }
          : {}),
        timezone: values.recurrence_timezone || "UTC",
        state: "enabled",
      };
      jobConfig.recurrence = recurrence;
    }

    const { error } = await supabase.from("jobs").insert({
      user_id: user.id,
      video_url:
        values.source_type === "url" ? values.video_url?.trim() || null : null,
      status: isScheduled ? "scheduled" : "pending",
      scheduled_at: scheduledAtIso,
      upload_to_youtube: values.upload_to_youtube,
      job_config: jobConfig,
    });

    if (error) {
      setSubmitError(error.message);
      return;
    }

    navigate("/jobs", { replace: true });
  };

  return (
    <div className="mx-auto max-w-2xl space-y-6">
      <div className="flex items-center gap-3">
        <Button variant="ghost" size="sm" asChild className="-ml-2">
          <Link to="/jobs">
            <ArrowLeft className="mr-1.5 h-4 w-4" />
            Back to Jobs
          </Link>
        </Button>
      </div>

      <div className="space-y-1.5">
        <h1 className="text-2xl font-semibold tracking-tight">Create Job</h1>
        <p className="text-sm text-muted-foreground">
          Configure source, clip timing, and publishing options for this job.
        </p>
      </div>

      {loadingDefaults ? (
        <div className="flex items-center justify-center rounded-xl border bg-card p-12 text-sm text-muted-foreground">
          <Loader2 className="mr-2 h-4 w-4 animate-spin" />
          Loading your default settings…
        </div>
      ) : (
        <form
          onSubmit={handleSubmit(onSubmit)}
          noValidate
          className="space-y-6 rounded-xl border bg-card p-6 shadow-sm"
        >
          {/* Source */}
          <div className="space-y-4">
            <h2 className="text-sm font-semibold uppercase tracking-wider text-muted-foreground">
              Source
            </h2>

            <Controller
              name="source_type"
              control={control}
              render={({ field }) => (
                <div className="grid grid-cols-2 gap-2 rounded-lg border bg-muted/30 p-1">
                  <button
                    type="button"
                    onClick={() => field.onChange("url")}
                    className={`flex items-center justify-center gap-2 rounded-md px-3 py-2 text-sm font-medium transition-colors ${
                      field.value === "url"
                        ? "bg-background text-foreground shadow-sm"
                        : "text-muted-foreground hover:text-foreground"
                    }`}
                  >
                    <Youtube className="h-4 w-4" />
                    YouTube URL
                  </button>
                  <button
                    type="button"
                    onClick={() => field.onChange("niche")}
                    className={`flex items-center justify-center gap-2 rounded-md px-3 py-2 text-sm font-medium transition-colors ${
                      field.value === "niche"
                        ? "bg-background text-foreground shadow-sm"
                        : "text-muted-foreground hover:text-foreground"
                    }`}
                  >
                    <Sparkles className="h-4 w-4" />
                    Niche Discovery
                  </button>
                </div>
              )}
            />

            {sourceType === "url" ? (
              <div className="space-y-1.5">
                <Label htmlFor="video_url">YouTube URL</Label>
                <Input
                  id="video_url"
                  type="url"
                  placeholder="https://www.youtube.com/watch?v=..."
                  {...register("video_url")}
                />
                {errors.video_url && (
                  <p className="text-xs text-destructive">
                    {errors.video_url.message}
                  </p>
                )}
              </div>
            ) : (
              <div className="space-y-4">
                <div className="space-y-1.5">
                  <Label htmlFor="niche">Niche Topic</Label>
                  <Input
                    id="niche"
                    placeholder="e.g. tech podcasts, fitness, finance"
                    {...register("niche")}
                  />
                  {errors.niche && (
                    <p className="text-xs text-destructive">
                      {errors.niche.message}
                    </p>
                  )}
                </div>
                <div className="grid gap-4 sm:grid-cols-2">
                  <div className="space-y-1.5">
                    <Label htmlFor="niche_days">Lookback Days</Label>
                    <Input
                      id="niche_days"
                      type="number"
                      min={1}
                      max={365}
                      {...register("niche_days")}
                    />
                  </div>
                  <div className="space-y-1.5">
                    <Label htmlFor="niche_language">Language</Label>
                    <Input
                      id="niche_language"
                      placeholder="en"
                      {...register("niche_language")}
                    />
                  </div>
                </div>
              </div>
            )}
          </div>

          {/* Clips & Timing */}
          <div className="space-y-4 border-t pt-6">
            <h2 className="text-sm font-semibold uppercase tracking-wider text-muted-foreground">
              Clips &amp; Timing
            </h2>

            <div className="flex items-center justify-between gap-4 rounded-lg border bg-muted/30 p-4">
              <div className="space-y-0.5">
                <Label htmlFor="all_clips" className="text-sm font-medium">
                  All Clips
                </Label>
                <p className="text-xs text-muted-foreground">
                  Process all detected clips instead of a fixed number.
                </p>
              </div>
              <Controller
                name="all_clips"
                control={control}
                render={({ field }) => (
                  <Switch
                    id="all_clips"
                    checked={field.value}
                    onCheckedChange={field.onChange}
                  />
                )}
              />
            </div>

            <div className="grid gap-4 sm:grid-cols-3">
              {!allClips && (
                <div className="space-y-1.5">
                  <Label htmlFor="clips">Number of Clips</Label>
                  <Input
                    id="clips"
                    type="number"
                    min={1}
                    max={10}
                    {...register("clips")}
                  />
                  {errors.clips && (
                    <p className="text-xs text-destructive">
                      {errors.clips.message}
                    </p>
                  )}
                </div>
              )}

              <div className="space-y-1.5">
                <Label htmlFor="min_sec">Min Duration (sec)</Label>
                <Input
                  id="min_sec"
                  type="number"
                  min={5}
                  max={180}
                  {...register("min_sec")}
                />
                {errors.min_sec && (
                  <p className="text-xs text-destructive">
                    {errors.min_sec.message}
                  </p>
                )}
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="max_sec">Max Duration (sec)</Label>
                <Input
                  id="max_sec"
                  type="number"
                  min={5}
                  max={180}
                  {...register("max_sec")}
                />
                {errors.max_sec && (
                  <p className="text-xs text-destructive">
                    {errors.max_sec.message}
                  </p>
                )}
              </div>
            </div>
          </div>

          {/* Publishing */}
          <div className="space-y-4 border-t pt-6">
            <h2 className="text-sm font-semibold uppercase tracking-wider text-muted-foreground">
              Publishing
            </h2>

            <div className="flex items-center justify-between gap-4 rounded-lg border bg-muted/30 p-4">
              <div className="space-y-0.5">
                <Label
                  htmlFor="upload_to_youtube"
                  className="text-sm font-medium"
                >
                  Upload to YouTube
                </Label>
                <p className="text-xs text-muted-foreground">
                  Automatically publish generated clips to your connected
                  YouTube channel.
                </p>
              </div>
              <Controller
                name="upload_to_youtube"
                control={control}
                render={({ field }) => (
                  <Switch
                    id="upload_to_youtube"
                    checked={field.value}
                    onCheckedChange={field.onChange}
                  />
                )}
              />
            </div>

            {uploadToYoutube && (
              <div className="space-y-1.5">
                <Label htmlFor="privacy">Privacy</Label>
                <select
                  id="privacy"
                  {...register("privacy")}
                  className="flex h-9 w-full rounded-md border border-input bg-background px-3 py-1 text-sm shadow-sm transition-colors focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
                >
                  <option value="private">Private</option>
                  <option value="unlisted">Unlisted</option>
                  <option value="public">Public</option>
                </select>
              </div>
            )}
          </div>

          {/* Schedule */}
          <div className="space-y-4 border-t pt-6">
            <h2 className="text-sm font-semibold uppercase tracking-wider text-muted-foreground">
              Schedule
            </h2>

            <Controller
              name="schedule_mode"
              control={control}
              render={({ field }) => (
                <div
                  className={`grid gap-2 rounded-lg border bg-muted/30 p-1 ${
                    sourceType === "niche" ? "grid-cols-3" : "grid-cols-2"
                  }`}
                >
                  <button
                    type="button"
                    onClick={() => field.onChange("now")}
                    className={`flex items-center justify-center gap-1.5 rounded-md px-3 py-2 text-sm font-medium transition-colors ${
                      field.value === "now"
                        ? "bg-background text-foreground shadow-sm"
                        : "text-muted-foreground hover:text-foreground"
                    }`}
                  >
                    Run now
                  </button>
                  <button
                    type="button"
                    onClick={() => field.onChange("once")}
                    className={`flex items-center justify-center gap-1.5 rounded-md px-3 py-2 text-sm font-medium transition-colors ${
                      field.value === "once"
                        ? "bg-background text-foreground shadow-sm"
                        : "text-muted-foreground hover:text-foreground"
                    }`}
                  >
                    <CalendarClock className="h-4 w-4" />
                    Schedule once
                  </button>
                  {sourceType === "niche" && (
                    <button
                      type="button"
                      onClick={() => field.onChange("recurring")}
                      className={`flex items-center justify-center gap-1.5 rounded-md px-3 py-2 text-sm font-medium transition-colors ${
                        field.value === "recurring"
                          ? "bg-background text-foreground shadow-sm"
                          : "text-muted-foreground hover:text-foreground"
                      }`}
                    >
                      <Repeat className="h-4 w-4" />
                      Repeat
                    </button>
                  )}
                </div>
              )}
            />

            {(scheduleMode === "once" || scheduleMode === "recurring") && (
              <div className="space-y-4 rounded-lg border bg-muted/20 p-4">
                <div className="space-y-1.5">
                  <Label htmlFor="scheduled_at">
                    {scheduleMode === "recurring"
                      ? "First Execution Date & Time"
                      : "Scheduled Date & Time"}
                  </Label>
                  <Controller
                    name="scheduled_at"
                    control={control}
                    render={({ field }) => (
                      <DateTimePicker
                        value={field.value ?? ""}
                        onChange={field.onChange}
                      />
                    )}
                  />
                  {errors.scheduled_at && (
                    <p className="text-xs text-destructive">
                      {errors.scheduled_at.message}
                    </p>
                  )}
                </div>

                {scheduleMode === "recurring" && sourceType === "niche" && (
                  <div className="space-y-4 border-t pt-4">
                    <div className="grid gap-4 sm:grid-cols-2">
                      <div className="space-y-1.5">
                        <Label htmlFor="recurrence_frequency">Frequency</Label>
                        <select
                          id="recurrence_frequency"
                          {...register("recurrence_frequency")}
                          className="flex h-9 w-full rounded-md border border-input bg-background px-3 py-1 text-sm shadow-sm transition-colors focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
                        >
                          {(Object.keys(FREQUENCY_LABELS) as RecurrenceFrequency[]).map(
                            (freq) => (
                              <option key={freq} value={freq}>
                                {FREQUENCY_LABELS[freq]}
                              </option>
                            )
                          )}
                        </select>
                      </div>

                      {recurrenceFrequency !== "weekdays" && (
                        <div className="space-y-1.5">
                          <Label htmlFor="recurrence_interval">
                            Every N{" "}
                            {recurrenceFrequency === "hourly"
                              ? "hour(s)"
                              : recurrenceFrequency === "daily"
                                ? "day(s)"
                                : recurrenceFrequency === "weekly"
                                  ? "week(s)"
                                  : "month(s)"}
                          </Label>
                          <Input
                            id="recurrence_interval"
                            type="number"
                            min={1}
                            max={365}
                            {...register("recurrence_interval")}
                          />
                        </div>
                      )}
                    </div>

                    {recurrenceFrequency === "weekdays" && (
                      <div className="space-y-1.5">
                        <Label>Days of Week</Label>
                        <div className="flex flex-wrap gap-2">
                          {WEEKDAY_OPTIONS.map((day) => {
                            const selected = recurrenceWeekdays.includes(day.value);
                            return (
                              <button
                                key={day.value}
                                type="button"
                                onClick={() => {
                                  const next = selected
                                    ? recurrenceWeekdays.filter((v) => v !== day.value)
                                    : [...recurrenceWeekdays, day.value].sort((a, b) => a - b);
                                  setValue("recurrence_weekdays", next, {
                                    shouldValidate: true,
                                  });
                                }}
                                className={`rounded-md border px-3 py-1.5 text-xs font-medium transition-colors ${
                                  selected
                                    ? "border-primary bg-primary text-primary-foreground"
                                    : "border-input bg-background text-muted-foreground hover:text-foreground"
                                }`}
                              >
                                {day.label}
                              </button>
                            );
                          })}
                        </div>
                        {errors.recurrence_weekdays && (
                          <p className="text-xs text-destructive">
                            {errors.recurrence_weekdays.message}
                          </p>
                        )}
                      </div>
                    )}

                    <div className="space-y-1.5">
                      <Label htmlFor="recurrence_timezone">Timezone</Label>
                      <select
                        id="recurrence_timezone"
                        {...register("recurrence_timezone")}
                        className="flex h-9 w-full rounded-md border border-input bg-background px-3 py-1 text-sm shadow-sm transition-colors focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
                      >
                        {COMMON_TIMEZONES.map((tz) => (
                          <option key={tz} value={tz}>
                            {tz}
                          </option>
                        ))}
                      </select>
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>

          {submitError && (
            <div className="rounded-lg border border-destructive/30 bg-destructive/10 px-4 py-3 text-sm text-destructive">
              {submitError}
            </div>
          )}

          <div className="flex items-center justify-end gap-3 border-t pt-4">
            <Button type="button" variant="outline" asChild>
              <Link to="/jobs">Cancel</Link>
            </Button>
            <Button type="submit" disabled={isSubmitting}>
              {isSubmitting ? (
                <>
                  <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                  Submitting…
                </>
              ) : (
                "Create Job"
              )}
            </Button>
          </div>
        </form>
      )}
    </div>
  );
}
