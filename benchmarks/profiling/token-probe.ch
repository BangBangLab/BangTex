Diagnostic only. Time one scanner attempt at a time, including restarts.

@x
@p procedure back_input; {undoes one token of input}
var p:pointer; {a token list of length one}
begin while (state=token_list)and(loc=null)and(token_type<>v_template) do
@y
@p procedure back_input;
var p:pointer;
begin bt_count(1);
while (state=token_list)and(loc=null)and(token_type<>v_template) do
@z

@x
begin restart: cur_cs:=0;
if state=token_list then
@y
@!stamp:btstamp;
@!path:integer;
begin bt_count(0); path:=-1; stamp:=0;
restart: if path>=0 then bt_finish(stamp,path);
stamp:=bt_begin; path:=0; cur_cs:=0;
if state=token_list then
@z

@x
@<If an alignment entry has just ended, take appropriate action@>;
exit:end;
@y
@<If an alignment entry has just ended, take appropriate action@>;
exit:bt_finish(stamp,path);
end;
@z

@x
  @<Insert the \(v)\<v_j> template and |goto restart|@>
@y
  begin path:=7; @<Insert the \(v)\<v_j> template and |goto restart|@>;
  end
@z

@x
  reswitch: cur_cmd:=cat_code(cur_chr);
@y
  reswitch: bt_count(6); cur_cmd:=cat_code(cur_chr);
@z

@x
        goto reswitch;
        end;
      goto not_exp;
@y
        bt_count(9); goto reswitch;
        end;
      goto not_exp;
@z

@x
  loc:=loc+2*sup_count-1;
  goto reswitch;
@y
  loc:=loc+2*sup_count-1;
  bt_count(9); goto reswitch;
@z

@x
    begin cur_cs:=t-cs_token_flag;
    cur_cmd:=eq_type(cur_cs); cur_chr:=equiv(cur_cs);
    if cur_cmd>=outer_call then
@y
    begin cur_cs:=t-cs_token_flag;
    cur_cmd:=eq_type(cur_cs); cur_chr:=equiv(cur_cs);
    path:=1;
    if (cur_cmd>car_ret)and(cur_cmd<=max_command) then bt_count(7);
    if cur_cmd>=outer_call then path:=6;
    if cur_cmd>=outer_call then
@z

@x
    begin cur_cmd:=t div max_char_val; cur_chr:=t mod max_char_val; return;
@y
    begin cur_cmd:=t div max_char_val; cur_chr:=t mod max_char_val;
    if (cur_cmd>=spacer)and(cur_cmd<=other_char) then path:=2 else path:=4;
    goto exit;
@z

@x
  else  begin cur_cmd:=t div max_char_val; cur_chr:=t mod max_char_val;
    case cur_cmd of
@y
  else  begin cur_cmd:=t div max_char_val; cur_chr:=t mod max_char_val;
    if (cur_cmd>=spacer)and(cur_cmd<=other_char) then path:=2
    else if cur_cmd=out_param then path:=3 else path:=4;
    case cur_cmd of
@z

@x
  end_token_list; goto restart; {resume previous level}
@y
  path:=5; end_token_list; goto restart;
@z

@x
begin cur_cs:=info(loc)-cs_token_flag; loc:=null;@/
@y
begin bt_count(8); cur_cs:=info(loc)-cs_token_flag; loc:=null;@/
@z

@x
incr(expand_depth_count);
@y
bt_count(2); incr(expand_depth_count);
@z

@x
begin restart: get_next;
@^inner loop@>
if cur_cmd<=max_command then goto done;
@y
var stamp:btstamp;
begin stamp:=bt_begin; bt_count(3);
restart: bt_count(4); get_next;
if cur_cmd<=max_command then goto done;
@z

@x
done: if cur_cs=0 then cur_tok:=(cur_cmd*max_char_val)+cur_chr
else cur_tok:=cs_token_flag+cur_cs;
end;
@y
done: if cur_cs=0 then cur_tok:=(cur_cmd*max_char_val)+cur_chr
else cur_tok:=cs_token_flag+cur_cs;
bt_finish(stamp,8);
end;
@z

@x
warning_index:=cur_cs; ref_count:=cur_chr; r:=link(ref_count); n:=0;
@y
bt_count(5);
warning_index:=cur_cs; ref_count:=cur_chr; r:=link(ref_count); n:=0;
@z

@x
  if not load_fmt_file then
@y
  bt_count(-1);
  if not load_fmt_file then
@z

@x
  w_close(fmt_file);
  eqtb:=zeqtb;
@y
  bt_count(-2);
  w_close(fmt_file);
  eqtb:=zeqtb;
@z

@x
else if cur_chr=2 then pseudo_start
@y
else if cur_chr=2 then begin bt_count(10); pseudo_start; end
@z
