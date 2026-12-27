import type { ObjectKey } from './contracts.generated'
import { canonicalKeys } from './objectKey'
import type { confirmPreviewPlanV2 } from './reviewPlan'
import { KeyList } from './ModelViews'
import type { useSession } from './session'
import { IssueRow } from './VersionViews'

export type CompletedPlan = NonNullable<ReturnType<typeof confirmPreviewPlanV2>>

export function ConfirmationGroups({ receipt, plan, locate, jump }: {
  receipt: NonNullable<ReturnType<typeof useSession.getState>['confirmationReceipt']>
  plan: CompletedPlan | null
  locate: (key: ObjectKey) => void
  jump?: Parameters<typeof IssueRow>[0]['jump']
}) {
  const groups: [string, ObjectKey[]][] = [
    ['已确认', receipt.accepted], ['原已核', canonicalKeys([...(plan?.C ?? []), ...receipt.skipped])],
    ['缺项未提交', plan?.waiting.map(row => row.key) ?? []],
    ['预览未通过', plan?.pending ?? []], ['服务端未通过', receipt.rejected],
  ]
  return <section><h3>确认回执 · 修订 {receipt.revision}</h3>
    {groups.map(([label, keys]) => <div key={label}><strong>{label} · {keys.length}</strong>
      <KeyList keys={keys} locate={locate} /></div>)}
    {receipt.issues.map((issue, index) => <IssueRow key={index} issue={issue} jump={jump} locate={locate} />)}
  </section>
}
