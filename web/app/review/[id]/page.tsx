import type { Metadata } from "next";
import { Header } from "@/components/shell";
import { ReviewPage } from "./review-page";

export const metadata: Metadata = { title: "Interview review", robots: { index: false } };

export default async function ReviewRoute({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <><Header /><main className="page" id="main" tabIndex={-1}><ReviewPage id={id} /></main></>;
}
