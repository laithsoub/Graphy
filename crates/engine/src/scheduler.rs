//! Dependency bookkeeping for background executors. No worker holds the session lock.
use document::{DagNode, Payload};
use std::collections::{BTreeMap, BTreeSet};

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Ticket {
    pub id: String,
    pub generation: u64,
}

#[derive(Default, Clone, Copy, Debug, PartialEq, Eq)]
pub enum Status {
    #[default]
    Clean,
    Dirty,
    Running,
    Failed,
    Blocked,
}

#[derive(Default)]
pub struct Scheduler {
    states: BTreeMap<String, (u64, Status)>,
}
impl Scheduler {
    pub fn invalidate(&mut self, nodes: &[DagNode], affected: &[String], generation: u64) {
        let valid: BTreeSet<_> = nodes.iter().map(|n| n.id.as_str()).collect();
        self.states.retain(|id, _| valid.contains(id.as_str()));
        let changed: BTreeSet<_> = affected.iter().map(String::as_str).collect();
        for node in nodes.iter().filter(|n| changed.contains(n.id.as_str())) {
            let status = match node.payload {
                Payload::Data { .. } | Payload::Info { .. } => Status::Clean,
                _ => Status::Dirty,
            };
            self.states.insert(node.id.clone(), (generation, status));
        }
    }
    pub fn status(&self, id: &str) -> Option<Status> {
        self.states.get(id).map(|s| s.1)
    }
    pub fn generation(&self, id: &str) -> Option<u64> {
        self.states.get(id).map(|s| s.0)
    }
    pub fn current(&self, id: &str, generation: u64) -> bool {
        self.states.get(id).is_some_and(|s| s.0 == generation)
    }
    pub fn set_status(&mut self, id: &str, generation: u64, status: Status) {
        self.states.insert(id.to_owned(), (generation, status));
    }
    // Claim at most the free worker count. A dependent waits on every input, including
    // a branch whose parent changed in an earlier, independent transaction.
    pub fn claim(&mut self, nodes: &[DagNode], capacity: usize) -> Vec<Ticket> {
        self.claim_where(nodes, capacity, |_| true)
    }
    pub fn claim_analyses(&mut self, nodes: &[DagNode], capacity: usize) -> Vec<Ticket> {
        self.claim_where(nodes, capacity, |n| {
            matches!(n.payload, Payload::Analysis { .. })
        })
    }
    fn claim_where<F>(&mut self, nodes: &[DagNode], capacity: usize, predicate: F) -> Vec<Ticket>
    where
        F: Fn(&DagNode) -> bool,
    {
        let mut jobs = Vec::new();
        for n in nodes {
            if self.status(&n.id) != Some(Status::Dirty) {
                continue;
            }
            if n.inputs.iter().any(|i| {
                matches!(
                    self.status(&i.source),
                    Some(Status::Failed | Status::Blocked)
                )
            }) {
                self.states.get_mut(&n.id).unwrap().1 = Status::Blocked;
                continue;
            }
            if !predicate(n) {
                continue;
            }
            if jobs.len() < capacity
                && n.inputs
                    .iter()
                    .all(|i| self.status(&i.source) == Some(Status::Clean))
            {
                let (generation, status) = self.states.get_mut(&n.id).unwrap();
                *status = Status::Running;
                jobs.push(Ticket {
                    id: n.id.clone(),
                    generation: *generation,
                })
            }
        }
        jobs
    }
    // A completion can publish only once. Replaced and deleted nodes reject old tickets.
    pub fn finish(&mut self, ticket: &Ticket, success: bool) -> bool {
        if let Some((generation, status)) = self.states.get_mut(&ticket.id) {
            if *generation == ticket.generation && *status == Status::Running {
                *status = if success {
                    Status::Clean
                } else {
                    Status::Failed
                };
                return true;
            }
        }
        false
    }
    /// Atomically settles child Result nodes belonging to a completed Analysis node.
    pub fn settle_analysis_results(&mut self, nodes: &[DagNode], analysis_id: &str, success: bool) {
        let target_status = if success {
            Status::Clean
        } else {
            Status::Blocked
        };
        for n in nodes {
            if matches!(n.payload, Payload::Result { .. })
                && n.inputs
                    .iter()
                    .any(|i| i.slot == "analysis" && i.source == analysis_id)
            {
                if let Some((_, status)) = self.states.get_mut(&n.id) {
                    *status = target_status;
                }
            }
        }
    }
}
