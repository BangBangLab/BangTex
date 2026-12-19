@x
@p function scan_toks(@!macro_def,@!xpand:boolean):pointer;
label found,done,done1,done2;
@y
@p function scan_toks(@!macro_def,@!xpand:boolean):pointer;
label found,done,done1,done2,done3;
@z
@x
@!s:halfword; {saved token}
@!p:pointer; {tail of the token list being built}
@y
@!s:halfword; {saved token}
@!cmd:eight_bits;
@!start_node:pointer;
@!p:pointer; {tail of the token list being built}
@z
@x
loop@+  begin if xpand then @<Expand the next part of the input@>
  else get_token;
@y
loop@+  begin
  if state=token_list then
    begin start_node:=p;
    while (loc<>null)and(avail<>null) do
      begin s:=info(loc);
      if s>=cs_token_flag then
        begin cmd:=eq_type(s-cs_token_flag);
        if (cmd<=mac_param)or(cmd>=outer_call)or(xpand and(cmd>max_command)) then goto done3;
        end
      else if s<(mac_param+1)*max_char_val then goto done3;
      q:=avail; avail:=link(q); link(p):=q; info(q):=s;
      p:=q; loc:=link(loc);
      @!stat incr(dyn_used);@+tats@;
      end;
    done3:if p<>start_node then
      begin link(p):=null;
      cur_tok:=info(p);
      if cur_tok>=cs_token_flag then
        begin cur_cs:=cur_tok-cs_token_flag; cur_cmd:=eq_type(cur_cs); cur_chr:=equiv(cur_cs);
        end
      else begin cur_cs:=0; cur_cmd:=cur_tok div max_char_val; cur_chr:=cur_tok mod max_char_val;
        end;
      if not xpand then no_new_control_sequence:=true;
      end;
    end;
  if xpand then @<Expand the next part of the input@>
  else get_token;
@z
@x
  else if cur_cmd=mac_param then
    if macro_def then @<Look for parameter number or \.{\#\#}@>;
  store_new_token(cur_tok);
  end
@y
  else if cur_cmd=mac_param then
    if macro_def then @<Look for parameter number or \.{\#\#}@>;
  fast_store_new_token(cur_tok);
  end
@z
