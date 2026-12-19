Test build only. Walk every argument before it is recycled. A one-character
confusion code keeps the string pool identical to the ordinary engine.

@x
@p procedure end_token_list; {leave a token-list input level}
@y
@p procedure end_token_list; {leave a token-list input level}
var check_node,check_tail:pointer;
@!check_nodes:integer;
@z

@x
        if param_stack[param_ptr]<>null then
          begin link(param_ends[param_ptr].lh):=avail;
@y
        check_node:=param_stack[param_ptr]; check_tail:=null; check_nodes:=0;
        while check_node<>null do
          begin incr(check_nodes);
          if check_nodes>param_ends[param_ptr].rh then confusion("L");
          check_tail:=check_node; check_node:=link(check_node);
          end;
        if check_nodes<>param_ends[param_ptr].rh then confusion("L");
        if param_stack[param_ptr]<>null then
          begin if check_tail<>param_ends[param_ptr].lh then confusion("T");
          link(param_ends[param_ptr].lh):=avail;
@z
