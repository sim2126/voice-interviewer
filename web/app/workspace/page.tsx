import type { Metadata } from "next";
import { Header } from "@/components/shell";
import { Workspace } from "./workspace";

export const metadata: Metadata = { title: "Recruiter workspace", robots: { index: false } };

export default function WorkspacePage() {
  return <><Header /><main className="page" id="main" tabIndex={-1}><Workspace /></main></>;
}
