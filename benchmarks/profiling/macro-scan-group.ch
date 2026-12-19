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
@z

@x
loop@+  begin fast_store_new_token(cur_tok); incr(arg_nodes); get_token;
@y
loop@+  begin fast_store_new_token(cur_tok); incr(arg_nodes);
  if state=token_list then if loc<>null then
    begin t:=info(loc);
    if t>=cs_token_flag then
      begin arg_cmd:=eq_type(t-cs_token_flag);
      if (arg_cmd>car_ret)and(arg_cmd<outer_call) then
        begin cur_cs:=t-cs_token_flag; cur_cmd:=arg_cmd; cur_chr:=equiv(cur_cs);
        cur_tok:=t; loc:=link(loc); no_new_control_sequence:=true; goto done2;
        end;
      end
    else if t>=mac_param*max_char_val then
      begin cur_cs:=0; cur_cmd:=t div max_char_val; cur_chr:=t mod max_char_val;
      cur_tok:=t; loc:=link(loc); no_new_control_sequence:=true; goto done2;
      end;
    end;
  get_token;
  done2:
@z
