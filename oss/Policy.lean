/-!
A small model of the slot policy in `handoff.py`. Core Lean 4 only.

The theorems are about this model. They do not verify the Python code, SQLite,
HMAC, slot sequencing or concurrency. `binding` and `digest` stand for the results
of the writer's two checks. Closing means that a trusted operator attested the
handoff. It does not mean that a draft exists or that anything is permitted.
-/

namespace Handoff

inductive Mode where
  | record | report | draft
  deriving DecidableEq, Repr

inductive Outcome where
  | candidates | empty | failed
  deriving DecidableEq, Repr

inductive State where
  | reserved | done
  deriving DecidableEq, Repr

/-- `H` holds, `N` has no evidence, `D` attests completion. -/
inductive Verdict where
  | H | N | D
  deriving DecidableEq, Repr

def modeOf (slot : Nat) : Mode :=
  if slot = 0 then .record else if slot % 2 = 1 then .report else .draft

def outcomeOf : Bool → List String → Outcome
  | false, _ => .failed
  | true, [] => .empty
  | true, _ :: _ => .candidates

/-- The candidate selected for a local draft, if any. -/
def select : Mode → Bool → List String → Option String
  | .draft, true, c :: _ => some c
  | _, _, _ => none

def initial : Option String → State
  | some _ => .reserved
  | none => .done

/-- `some .done` if the reservation closes, `none` if nothing changes. -/
def close : State → Verdict → Bool → Bool → Option State
  | .reserved, .D, true, true => some .done
  | _, _, _, _ => none

/-! ### Closing -/

/-- A close needs a reserved slot, verdict `D` and both matches. -/
theorem close_iff (s : State) (v : Verdict) (binding digest : Bool) (t : State) :
    close s v binding digest = some t ↔
      s = .reserved ∧ v = .D ∧ binding = true ∧ digest = true ∧ t = .done := by
  cases s <;> cases v <;> cases binding <;> cases digest <;> cases t <;> decide

/-- After one close, no verdict or evidence closes the slot again. -/
theorem no_second_close {s t : State} {v : Verdict} {binding digest : Bool}
    (h : close s v binding digest = some t)
    (v' : Verdict) (binding' digest' : Bool) :
    close t v' binding' digest' = none := by
  have ht : t = .done := ((close_iff s v binding digest t).mp h).2.2.2.2
  subst ht
  cases v' <;> cases binding' <;> cases digest' <;> rfl

/-! ### Selecting -/

theorem no_draft_on_failed (m : Mode) (cs : List String) :
    select m false cs = none := by
  cases m <;> cases cs <;> rfl

theorem no_draft_on_empty (m : Mode) (ok : Bool) : select m ok [] = none := by
  cases m <;> cases ok <;> rfl

theorem no_draft_on_record (ok : Bool) (cs : List String) :
    select (modeOf 0) ok cs = none := by
  have h : modeOf 0 = .record := rfl
  rw [h]
  cases ok <;> cases cs <;> rfl

theorem no_draft_on_report (n : Nat) (ok : Bool) (cs : List String) :
    select (modeOf (2 * n + 1)) ok cs = none := by
  have h0 : ¬ (2 * n + 1 = 0) := by omega
  have h1 : (2 * n + 1) % 2 = 1 := by omega
  have h : modeOf (2 * n + 1) = .report := by
    unfold modeOf
    rw [if_neg h0, if_pos h1]
  rw [h]
  cases ok <;> cases cs <;> rfl

#print axioms close_iff
#print axioms no_second_close
#print axioms no_draft_on_failed
#print axioms no_draft_on_empty
#print axioms no_draft_on_record
#print axioms no_draft_on_report

/-! ### Fixed vectors: mode, outcome, selection, initial state -/

def vector (slot : Nat) (ok : Bool) : Mode × Outcome × Option String × State :=
  let ranked := ["octo/zeta#7", "octo/alpha#3"]
  let selected := select (modeOf slot) ok ranked
  (modeOf slot, outcomeOf ok ranked, selected, initial selected)

#eval vector 0 true   -- record, candidates, none, done
#eval vector 1 true   -- report, candidates, none, done
#eval vector 2 true   -- draft, candidates, some "octo/zeta#7", reserved
#eval vector 4 false  -- draft, failed, none, done

end Handoff
