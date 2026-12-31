import { useState } from "react";
import { format } from "date-fns";
import { CalendarIcon } from "lucide-react";
import { cn } from "../lib/utils";
import { Button } from "./ui/button";
import { Calendar } from "./ui/calendar";
import { Input } from "./ui/input";
import { Popover, PopoverContent, PopoverTrigger } from "./ui/popover";

interface DateTimePickerProps {
  /** Value in `YYYY-MM-DDTHH:mm` format (local time), or empty string. */
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  disabled?: boolean;
  className?: string;
}

function pad(n: number): string {
  return String(n).padStart(2, "0");
}

function parseValue(value: string): { date: Date | undefined; time: string } {
  if (!value) {
    return { date: undefined, time: "12:00" };
  }
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) {
    return { date: undefined, time: "12:00" };
  }
  return {
    date: d,
    time: `${pad(d.getHours())}:${pad(d.getMinutes())}`,
  };
}

function formatToValue(date: Date, time: string): string {
  const [hh, mm] = time.split(":").map((part) => Number.parseInt(part, 10));
  const hours = Number.isFinite(hh) ? Math.min(23, Math.max(0, hh)) : 0;
  const minutes = Number.isFinite(mm) ? Math.min(59, Math.max(0, mm)) : 0;
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(hours)}:${pad(minutes)}`;
}

export function DateTimePicker({
  value,
  onChange,
  placeholder = "Pick a date and time",
  disabled = false,
  className,
}: DateTimePickerProps) {
  const [open, setOpen] = useState(false);
  const { date, time } = parseValue(value);

  const today = new Date();
  today.setHours(0, 0, 0, 0);

  const handleDateSelect = (selected: Date | undefined) => {
    if (!selected) return;
    onChange(formatToValue(selected, time));
  };

  const handleTimeChange = (nextTime: string) => {
    const baseDate = date ?? new Date();
    onChange(formatToValue(baseDate, nextTime));
  };

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button
          type="button"
          variant="outline"
          disabled={disabled}
          className={cn(
            "w-full justify-start text-left font-normal",
            !date && "text-muted-foreground",
            className
          )}
        >
          <CalendarIcon className="mr-2 h-4 w-4 shrink-0" />
          <span className="truncate">
            {date ? `${format(date, "MMM d, yyyy")} · ${format(date, "h:mm a")}` : placeholder}
          </span>
        </Button>
      </PopoverTrigger>
      <PopoverContent className="w-auto p-0" align="start">
        <Calendar
          mode="single"
          selected={date}
          onSelect={handleDateSelect}
          disabled={(d) => d < today}
          initialFocus
        />
        <div className="flex items-center justify-between gap-2 border-t p-3">
          <span className="text-xs font-medium text-muted-foreground">Time</span>
          <Input
            type="time"
            value={time}
            onChange={(e) => handleTimeChange(e.target.value)}
            className="h-8 w-32 text-xs"
          />
        </div>
      </PopoverContent>
    </Popover>
  );
}
