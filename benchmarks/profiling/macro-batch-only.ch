@x
label exit, continue, done, done1, found;
@y
label exit, continue, done, done1, done2, found;
@z
@x
@!arg_nodes:halfword; {unlike |m|, count all tokens inside groups}
@y
@!arg_nodes:halfword; {unlike |m|, count all tokens inside groups}
@!arg_cmd:eight_bits;
@!arg_first:halfword;
@z
@x
loop@+  begin fast_store_new_token(cur_tok); incr(arg_nodes); get_token;
@y
loop@+  begin fast_store_new_token(cur_tok); incr(arg_nodes);
  if state=token_list then
    begin arg_first:=arg_nodes;
    while (loc<>null)and(avail<>null) do
      begin t:=info(loc);
      if t>=cs_token_flag then
        begin if t=par_token then goto done2;
        arg_cmd:=eq_type(t-cs_token_flag);
        if (arg_cmd>=outer_call)or((arg_cmd>=tab_mark)and(arg_cmd<=car_ret)) then goto done2;
        end
      else if t<mac_param*max_char_val then goto done2;
      q:=avail; avail:=link(q); link(p):=q; info(q):=t;
      p:=q; incr(arg_nodes); loc:=link(loc);
      end;
    done2:if arg_nodes>arg_first then
      begin link(p):=null;
      @!stat dyn_used:=dyn_used+(arg_nodes-arg_first);@+tats@;
      cur_tok:=info(p);
      if cur_tok>=cs_token_flag then
        begin cur_cs:=cur_tok-cs_token_flag; cur_cmd:=eq_type(cur_cs); cur_chr:=equiv(cur_cs);
        end
      else begin cur_cs:=0; cur_cmd:=cur_tok div max_char_val; cur_chr:=cur_tok mod max_char_val;
        end;
      end;
    end;
  get_token;
@z
