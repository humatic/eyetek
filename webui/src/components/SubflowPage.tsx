// Frame for a step-by-step flow (calibration setup, training): a back link,
// a title, the content, and the main action at the bottom.

import { ChevronLeft } from "lucide-react"
import type { ReactNode } from "react"
import { Link } from "react-router"

import { PageHeader } from "@/components/common"
import { Button } from "@/components/ui/button"

export function SubflowPage({
  backTo,
  backLabel,
  title,
  description,
  children,
  footer,
  wide = false,
}: {
  backTo: string
  backLabel: string
  title: string
  description?: ReactNode
  children: ReactNode
  footer?: ReactNode
  wide?: boolean // as wide as the main pages, rather than a narrow column
}) {
  return (
    <div className={wide ? "space-y-6" : "mx-auto max-w-3xl space-y-6"}>
      <Button variant="ghost" asChild className="-ml-3">
        <Link to={backTo}>
          <ChevronLeft aria-hidden />
          {backLabel}
        </Link>
      </Button>
      <PageHeader title={title} description={description} />
      {children}
      {footer && <div className="flex flex-wrap justify-end gap-3">{footer}</div>}
    </div>
  )
}
