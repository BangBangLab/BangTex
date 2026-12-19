Diagnostic only. Check every cached definition at its last reference,
before the tail is linked back into avail. Bound the walk even on a cycle.
Use one-character diagnostics to preserve the format's string pool.

@x
var k:integer;
begin if token_ref_count(p)<>null then decr(token_ref_count(p))
@y
var k,remaining:integer;
@!check_node:pointer;
begin if token_ref_count(p)<>null then decr(token_ref_count(p))
@z

@x
    begin def_heads[k]:=0;
    link(def_ends[k].lh):=avail; avail:=p;
@y
    begin def_heads[k]:=0;
    check_node:=p; remaining:=def_ends[k].rh;
    while remaining>1 do
      begin check_node:=link(check_node); decr(remaining);
      if check_node=null then confusion("L");
      end;
    if (remaining<>1)or(link(check_node)<>null) then confusion("L");
    if check_node<>def_ends[k].lh then confusion("T");
    link(def_ends[k].lh):=avail; avail:=p;
@z
