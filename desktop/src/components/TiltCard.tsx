// A panel that tilts toward the pointer in 3D, with a soft light that follows it.
import { useRef, type HTMLAttributes, type ReactNode } from "react";
import { motion, type HTMLMotionProps } from "framer-motion";
import { prefersReducedMotion } from "../util";

type Props = { children: ReactNode; max?: number; className?: string } & Omit<HTMLMotionProps<"div">, "children">;

export default function TiltCard({ children, max = 7, className = "", ...rest }: Props) {
  const ref = useRef<HTMLDivElement>(null);
  const reduce = prefersReducedMotion();

  const move: HTMLAttributes<HTMLDivElement>["onPointerMove"] = (e) => {
    const el = ref.current;
    if (!el || reduce || e.pointerType === "touch") return;
    const r = el.getBoundingClientRect();
    const px = (e.clientX - r.left) / r.width, py = (e.clientY - r.top) / r.height;
    el.style.setProperty("--rx", `${(0.5 - py) * max}deg`);
    el.style.setProperty("--ry", `${(px - 0.5) * max}deg`);
    el.style.setProperty("--mx", `${px * 100}%`);
    el.style.setProperty("--my", `${py * 100}%`);
  };
  const leave = () => {
    const el = ref.current;
    if (!el) return;
    el.style.setProperty("--rx", "0deg");
    el.style.setProperty("--ry", "0deg");
  };

  return (
    <motion.div ref={ref} className={`tilt ${className}`} onPointerMove={move} onPointerLeave={leave} {...rest}>
      <div className="tilt-inner">{children}</div>
    </motion.div>
  );
}
