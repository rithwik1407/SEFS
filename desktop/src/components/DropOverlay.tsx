// Drag files from Explorer anywhere onto the window to add them.
import { AnimatePresence, motion } from "framer-motion";
import { useEffect, useRef, useState } from "react";
import { useUploads } from "../uploads";
import { UploadIcon } from "./Icons";

export default function DropOverlay({ onDropped }: { onDropped: () => void }) {
  const [active, setActive] = useState(false);
  const depth = useRef(0);
  const { add } = useUploads();

  useEffect(() => {
    const hasFiles = (e: DragEvent) => Array.from(e.dataTransfer?.types ?? []).includes("Files");
    const enter = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      depth.current += 1;
      setActive(true);
    };
    const over = (e: DragEvent) => hasFiles(e) && e.preventDefault();
    const leave = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      depth.current = Math.max(0, depth.current - 1);
      if (depth.current === 0) setActive(false);
    };
    const drop = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      depth.current = 0;
      setActive(false);
      const files = Array.from(e.dataTransfer?.files ?? []);
      if (files.length) {
        add(files);
        onDropped();
      }
    };
    window.addEventListener("dragenter", enter);
    window.addEventListener("dragover", over);
    window.addEventListener("dragleave", leave);
    window.addEventListener("drop", drop);
    return () => {
      window.removeEventListener("dragenter", enter);
      window.removeEventListener("dragover", over);
      window.removeEventListener("dragleave", leave);
      window.removeEventListener("drop", drop);
    };
  }, [add, onDropped]);

  return (
    <AnimatePresence>
      {active && (
        <motion.div className="drop-overlay" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}>
          <motion.div className="drop-card" initial={{ scale: 0.9, rotateX: 18 }} animate={{ scale: 1, rotateX: 0 }}
            transition={{ type: "spring", stiffness: 260, damping: 20 }}>
            <motion.span animate={{ y: [0, -8, 0] }} transition={{ repeat: Infinity, duration: 1.4 }}>
              <UploadIcon width={40} height={40} />
            </motion.span>
            <h2>Drop to add to your workspace</h2>
            <p>PDF, TXT and MD files. SEFS reads them and files each one into a folder named after its content.</p>
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}
