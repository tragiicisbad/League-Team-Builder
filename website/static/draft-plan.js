// Pure local calculations. No storage, network calls or DOM access.
const draftPlan = (() => {
  const roles = ['Top','Jungle','Mid','ADC','Support'];
  function toggle(plan, id, lane) {
    const next = {...plan};
    for (const key of Object.keys(next)) if (next[key] === lane) delete next[key];
    if (plan[id] !== lane) next[id] = lane;
    return next;
  }

  // Match every player to a separate (team, role) slot, including the undrafted pool.
  function possible(state, plan, extra = []) {
    const sides = new Map();
    state.teams.forEach((team,t) => team.forEach(id => sides.set(id,t)));
    for (const [t,id] of extra) {
      if (sides.has(id) && sides.get(id) !== t) return false;
      sides.set(id,t);
    }
    const choices = state.players.map((p,id) => {
      const lanes = plan[id] ? p.allowed.filter(r => r === plan[id]) : p.allowed;
      return (sides.has(id) ? [sides.get(id)] : [0,1]).flatMap(t => lanes.map(r => t+r));
    });
    const owners = new Map();
    function place(id,seen) {
      for (const slot of choices[id]) {
        if (seen.has(slot)) continue;
        seen.add(slot);
        if (!owners.has(slot) || place(owners.get(slot),seen)) {
          owners.set(slot,id);
          return true;
        }
      }
      return false;
    }
    return choices.every((_,id) => place(id,new Set()));
  }

  return {roles,toggle,possible};
})();
