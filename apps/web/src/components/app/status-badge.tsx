import {
  BanIcon,
  CheckCircle2Icon,
  CircleDashedIcon,
  Clock3Icon,
  HandIcon,
  Loader2Icon,
  ShieldAlertIcon,
  XCircleIcon,
} from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";

type Tone = "neutral" | "info" | "success" | "warning" | "danger";

const TONES: Record<Tone, string> = {
  neutral: "bg-muted text-muted-foreground",
  info: "bg-primary/10 text-primary",
  success: "bg-success/12 text-success",
  warning: "bg-warning/15 text-warning",
  danger: "bg-destructive/10 text-destructive",
};

const STATUS: Record<string, { label: string; tone: Tone; icon: React.ElementType; spin?: boolean }> = {
  queued: { label: "Queued", tone: "neutral", icon: CircleDashedIcon },
  running: { label: "Running", tone: "info", icon: Loader2Icon, spin: true },
  awaiting_approval: { label: "Awaiting approval", tone: "warning", icon: HandIcon },
  succeeded: { label: "Succeeded", tone: "success", icon: CheckCircle2Icon },
  success: { label: "Success", tone: "success", icon: CheckCircle2Icon },
  failed: { label: "Failed", tone: "danger", icon: XCircleIcon },
  error: { label: "Error", tone: "danger", icon: XCircleIcon },
  cancelled: { label: "Cancelled", tone: "neutral", icon: BanIcon },
  pending: { label: "Pending", tone: "warning", icon: Clock3Icon },
  approved: { label: "Approved", tone: "success", icon: CheckCircle2Icon },
  rejected: { label: "Rejected", tone: "danger", icon: XCircleIcon },
  expired: { label: "Expired", tone: "neutral", icon: Clock3Icon },
  denied: { label: "Denied", tone: "danger", icon: ShieldAlertIcon },
  blocked: { label: "Blocked", tone: "danger", icon: ShieldAlertIcon },
};

export function StatusBadge({ status, className }: { status: string; className?: string }) {
  const meta = STATUS[status] ?? { label: status, tone: "neutral" as Tone, icon: CircleDashedIcon };
  const Icon = meta.icon;
  return (
    <Badge className={cn(TONES[meta.tone], className)}>
      <Icon className={cn(meta.spin && "animate-spin")} data-icon="inline-start" />
      {meta.label}
    </Badge>
  );
}

const RISK: Record<string, Tone> = { read: "neutral", write: "warning", critical: "danger" };

export function RiskBadge({ risk }: { risk: string }) {
  return <Badge className={TONES[RISK[risk] ?? "neutral"]}>{risk} risk</Badge>;
}

export function ToneBadge({ tone, children }: { tone: Tone; children: React.ReactNode }) {
  return <Badge className={TONES[tone]}>{children}</Badge>;
}
