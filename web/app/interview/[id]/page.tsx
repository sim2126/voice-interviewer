import type { Metadata } from "next";
import { InterviewRoom } from "./interview-room";

export const metadata: Metadata = { title: "Interview room", robots: { index: false } };

export default async function InterviewPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <InterviewRoom id={id} />;
}
