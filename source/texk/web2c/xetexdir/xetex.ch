/****************************************************************************\
 Part of the XeTeX typesetting system
 Copyright (c) 1994-2008 by SIL International
 Copyright (c) 2009-2012 by Jonathan Kew
 Copyright (c) 2012 by Khaled Hosny

 SIL Author(s): Jonathan Kew

Permission is hereby granted, free of charge, to any person obtaining
a copy of this software and associated documentation files (the
"Software"), to deal in the Software without restriction, including
without limitation the rights to use, copy, modify, merge, publish,
distribute, sublicense, and/or sell copies of the Software, and to
permit persons to whom the Software is furnished to do so, subject to
the following conditions:

The above copyright notice and this permission notice shall be
included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND,
EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF
MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND
NONINFRINGEMENT. IN NO EVENT SHALL THE COPYRIGHT HOLDERS BE LIABLE
FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF
CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION
WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

Except as contained in this notice, the name of the copyright holders
shall not be used in advertising or otherwise to promote the sale,
use or other dealings in this Software without prior written
authorization from the copyright holders.
\****************************************************************************/

@x
\let\maybe=\iffalse
@y
\let\maybe=\iftrue
@z

@x [1] m.2 l.188 - banner
@d banner==TeX_banner
@d banner_k==TeX_banner_k
@y
@d banner==conststringcast(bangtex_banner)
@d banner_k==conststringcast(bangtex_banner)
@z

@x [2.20] l.579 - printable characters
xchr: array [ASCII_code] of text_char;
   { specifies conversion of output characters }
xprn: array [ASCII_code] of ASCII_code;
   { non zero iff character is printable }
@y
@!xchr: ^text_char;
  {dummy variable so tangle doesn't complain; not actually used}
@z

@x [2.23] l.723 - Translate characters if desired, otherwise allow them all.
{Initialize |xchr| to the identity mapping.}
for i:=0 to @'37 do xchr[i]:=i;
for i:=@'177 to @'377 do xchr[i]:=i;
@y
@z

@x [2.24] l.733 - Don't reinitialize xord.
for i:=0 to @'176 do xord[xchr[i]]:=i;
{Set |xprn| for printable ASCII, unless |eight_bit_p| is set.}
for i:=0 to 255 do xprn[i]:=(eight_bit_p or ((i>=" ")and(i<="~")));

{The idea for this dynamic translation comes from the patch by
 Libor Skarvada \.{<libor@@informatics.muni.cz>}
 and Petr Sojka \.{<sojka@@informatics.muni.cz>}. I didn't use any of the
 actual code, though, preferring a more general approach.}

{This updates the |xchr|, |xord|, and |xprn| arrays from the provided
 |translate_filename|.  See the function definition in \.{texmfmp.c} for
 more comments.}
if translate_filename then read_tcx_file;
@y
@z

@x [3.26] l.789 - name_of_file is no longer an array
@!name_of_file:^text_char;
@y
@!name_of_file:^UTF8_code; {we build filenames in utf8 to pass to the OS}
@z

@x
@!name_of_file16:array[1..file_name_size] of UTF16_code;@;@/
@y
@!name_of_file16:^UTF16_code;
@z

@x [3.30] l.888 - Array size of input buffer is determined at runtime.
@!buffer:^ASCII_code; {lines of characters being read}
@y
@!buffer:^UnicodeScalar; {lines of characters being read}
@z

@x [3.32] l.961 - `term_in' and `term_out' are standard input and output.
@d term_in==stdin {the terminal as an input file}
@y
@z

@x [3.32] l.961
@!bound_default:integer; {temporary for setup}
@y
@!term_in:unicode_file;
@#
@!bound_default:integer; {temporary for setup}
@z

@x [3.37] l.1055 - BangTex Zygote: skip terminal prompt during warmup.
@p function init_terminal:boolean; {gets the terminal input started}
label exit;
begin t_open_in;
@y
@p function init_terminal:boolean; {gets the terminal input started}
label exit;
begin if bangtex_zygote_warmup then
  begin last:=first; loc:=first; buffer[first]:=0;
  init_terminal:=true; goto exit;
  end;
t_open_in;
@z

@x [5.61] l.1536 - BangTex Zygote: skip banner during warmup, match cold banner in child.
if src_specials_p or file_line_error_style_p or parse_first_line_p then
  wterm(banner_k)
else
  wterm(banner);
wterm(version_string);
if format_ident=0 then wterm_ln(' (preloaded format=',dump_name,')')
else  begin slow_print(format_ident); print_ln;
  end;
if shellenabledp then begin
  wterm(' ');
  if restrictedshell then begin
    wterm('restricted ');
  end;
  wterm_ln('\write18 enabled.');
end;
if src_specials_p then begin
  wterm_ln(' Source specials enabled.')
end;
if translate_filename then begin
  wterm(' (');
  fputs(translate_filename, stdout);
  wterm_ln(')');
end;
@y
if not bangtex_zygote_warmup then begin
if src_specials_p or file_line_error_style_p or parse_first_line_p then
  wterm(banner_k)
else
  wterm(banner);
wterm(version_string);
if (format_ident=0) or bangtex_zygote_child then
  wterm_ln(' (preloaded format=',dump_name,')')
else  begin slow_print(format_ident); print_ln;
  end;
if shellenabledp then begin
  wterm(' ');
  if restrictedshell then begin
    wterm('restricted ');
  end;
  wterm_ln('\write18 enabled.');
end;
if src_specials_p then begin
  wterm_ln(' Source specials enabled.')
end;
if translate_filename then begin
  wterm(' (WARNING: translate-file "');
  fputs(translate_filename, stdout);
  wterm_ln('" ignored)');
end;
end;
@z

@x We add a new |history| value for failure of the output driver
has been detected. It has four possible values: |spotless|, |warning_issued|,
|error_message_issued|, and |fatal_error_stop|.
@y
has been detected. It has five possible values: |spotless|, |warning_issued|,
|error_message_issued|, |fatal_error_stop|, and |output_failure|.
@z

@x
@d fatal_error_stop=3 {|history| value when termination was premature}
@y
@d fatal_error_stop=3 {|history| value when termination was premature}
@d output_failure=4 {|history| value when output driver returned an error}
@z

@x
@!history:spotless..fatal_error_stop; {has the source input been clean so far?}
@y
@!history:spotless..output_failure; {has the source input been clean so far?}
@z

@x [6.84] l.1904 - Implement the switch-to-editor option.
    begin edit_name_start:=str_start[edit_file.name_field];
    edit_name_length:=str_start[edit_file.name_field+1] -
                      str_start[edit_file.name_field];
@y
    begin edit_name_start:=str_start_macro(edit_file.name_field);
    edit_name_length:=str_start_macro(edit_file.name_field+1) -
                      str_start_macro(edit_file.name_field);
@z

@x [8.110] l.2423
@d max_halfword==@"FFFFFFF {largest allowable value in a |halfword|}
@y
@d max_halfword==@"3FFFFFFF {largest allowable value in a |halfword|}
@z

@x [12] Keep the format handle private to the byte stream implementation.
@!word_file = gzFile;
@y
@!word_file = bangtexformat;
@z

[13] Keep a small direct-mapped cache of completed macro definitions.
The head is the reference-count node, never a control-sequence number:
aliases and active expansions can outlive a redefinition. Zero denotes
an empty slot (one-word nodes are above lo_mem_max). Only definitions
made by this run are cached. Collisions and undumped lists take the
ordinary path. The cache is not part of the format.
@x
@d info(#) == mem[#].hh.lh {the |info| field of a memory word}
@y
@d info(#) == mem[#].hh.lh {the |info| field of a memory word}
@d def_cache_size=1024
@d def_slot(#)==((#) mod def_cache_size)
@z

@x
@!avail : pointer; {head of the list of available one-word nodes}
@y
@!avail : pointer; {head of the list of available one-word nodes}
@!def_heads:array[0..def_cache_size-1] of pointer;
@!def_ends:array[0..def_cache_size-1] of two_halves;
@!list_nodes:integer; {node count returned alongside the tail of a token list}
@z

@x [14] BangTex: unlink cached definitions only at the last reference.
begin if token_ref_count(p)=null then flush_list(p)
else decr(token_ref_count(p));
@y
var k:integer;
begin if token_ref_count(p)<>null then decr(token_ref_count(p))
else begin k:=def_slot(p);
  if def_heads[k]=p then
    begin def_heads[k]:=0;
    link(def_ends[k].lh):=avail; avail:=p;
    @!stat dyn_used:=dyn_used-def_ends[k].rh;@+tats@;
    end
  else flush_list(p);
  end;
@z

@x [15.209] l.4165
@d shorthand_def=95 {code definition ( \.{\\chardef}, \.{\\countdef}, etc.~)}
@y
@d shorthand_def=97 {code definition ( \.{\\chardef}, \.{\\countdef}, etc.~)}
@z

@x [16.215] - e-TeX last_node_type
last_glue:=max_halfword; last_penalty:=0; last_kern:=0;
@y
last_glue:=max_halfword; last_penalty:=0; last_kern:=0;
last_node_type:=-1;
@z

@x [17.222] l.4523 - frozen_special, for source specials.
@d frozen_null_font=frozen_control_sequence+11
@y
@d frozen_null_font=frozen_control_sequence+12+prim_size
@z

@x [17.230] l.4731
@d char_sub_code_base=math_code_base+256 {table of character substitutions}
@d int_base=char_sub_code_base+256 {beginning of region 5}
@y
@d char_sub_code_base=math_code_base+number_usvs {table of character substitutions}
@d int_base=char_sub_code_base+number_usvs {beginning of region 5}
@z

@x [17.236] l.4960 - first web2c, then e-TeX additional integer parameters
@d int_pars=web2c_int_pars {total number of integer parameters}
@#
@d etex_int_base=tex_int_pars {base for \eTeX's integer parameters}
@y
@d etex_int_base=web2c_int_pars {base for \eTeX's integer parameters}
@z

@x [22.304] l.6536 - texarray; additions for file:line:error style.
@!input_file : ^alpha_file;
@y
@!input_file : ^unicode_file;
@z

@x [22.308] BangTex: save each macro argument's tail and node count.
@!param_stack: ^pointer;
  {token list pointers for parameters}
@y
@!param_stack: ^pointer;
  {token list pointers for parameters}
@!param_ends: ^two_halves;
  {|lh| is the tail of a nonempty argument, |rh| its actual node count}
@z

@x [23] BangTex: splice the argument back into |avail| in the original order.
        flush_list(param_stack[param_ptr]);
@y
        if param_stack[param_ptr]<>null then
          begin link(param_ends[param_ptr].lh):=avail;
          avail:=param_stack[param_ptr];
          @!stat dyn_used:=dyn_used-param_ends[param_ptr].rh;@+tats@;
          end;
@z

[24] BangTex: keep the file scanner and its temporaries off the common
token-list path. EOF, inserted lists and error recovery may change the
input stack. Return to get_next for every restart and alignment check.
The end-of-read sentinel has command zero, so it never starts a template.
@x
@p procedure get_next; {sets |cur_cmd|, |cur_chr|, |cur_cs| to next token}
@y
@p function read_file_token:boolean; {false asks the caller to restart}
@z

@x
@!t:halfword; {a token}
@!cat:0..max_char_code; {|cat_code(cur_chr)|, usually}
@y
@!cat:0..max_char_code; {|cat_code(cur_chr)|, usually}
@z

@x
begin restart: cur_cs:=0;
if state<>token_list then
@<Input from external file, |goto restart| if no input found@>
else @<Input from token list, |goto restart| if end of list or
  if a parameter needs to be expanded@>;
@<If an alignment entry has just ended, take appropriate action@>;
exit:end;
@y
begin read_file_token:=true;
@<Input from external file, |goto restart| if no input found@>;
return;
restart: read_file_token:=false;
exit:end;

procedure get_next;
label restart,exit;
var t:halfword;
begin restart: cur_cs:=0;
if state=token_list then
  begin @<Input from token list, |goto restart| if end of list or
    if a parameter needs to be expanded@>;
  end
else if not read_file_token then goto restart;
@<If an alignment entry has just ended, take appropriate action@>;
exit:end;
@z

@x [24] Ordinary character tokens above the alignment codes need no switch.
  else  begin cur_cmd:=t div max_char_val; cur_chr:=t mod max_char_val;
    case cur_cmd of
@y
  else if t>=mac_param*max_char_val then
    begin cur_cmd:=t div max_char_val; cur_chr:=t mod max_char_val; return;
    end
  else  begin cur_cmd:=t div max_char_val; cur_chr:=t mod max_char_val;
    case cur_cmd of
@z

@x [24] Push a parameter just as begin_token_list does for type parameter.
begin begin_token_list(param_stack[param_start+cur_chr-1],parameter);
goto restart;
end
@y
begin t:=param_stack[param_start+cur_chr-1];
push_input; state:=token_list; start:=t; token_type:=parameter; loc:=t;
goto restart;
end
@z

[25] BangTex: read simple argument tokens without re-entering get_next.
A character brace changes align_state. A control sequence with the same
meaning does not. Leave loc untouched for get_token on template switches,
parameter substitution, outer commands, suppression markers and list ends.
The parameter delimiter and illegal par checks remain in the caller.
The grouped argument scanner and scan_general_text can both copy
ordinary runs from a token list. Stop before any special token, restore
the last token state and terminate the new list before calling out.
@x
@<Declare the procedure called |macro_call|@>=
procedure macro_call; {invokes a user-defined control sequence}
label exit, continue, done, done1, found;
@y
@d copy_token_run(#)==
  if state=token_list then
    begin arg_first:=arg_nodes;
    while (loc<>null)and(avail<>null) do
      begin t:=info(loc);
      if t>=cs_token_flag then
        begin if t=par_token then goto #;
        arg_cmd:=eq_type(t-cs_token_flag);
        if (arg_cmd>=outer_call)or((arg_cmd>=tab_mark)and(arg_cmd<=car_ret)) then goto #;
        end
      else if t<mac_param*max_char_val then goto #;
      q:=avail; avail:=link(q); link(p):=q; info(q):=t;
      p:=q; incr(arg_nodes); loc:=link(loc);
      end;
    #:if arg_nodes>arg_first then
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
@d read_arg_token(#)==
  begin if state=token_list then if loc<>null then
    begin t:=info(loc);
    if t>=cs_token_flag then
      begin arg_cmd:=eq_type(t-cs_token_flag);
      if (arg_cmd<outer_call)and((arg_cmd>car_ret)or(arg_cmd<tab_mark)) then
        begin cur_cs:=t-cs_token_flag; cur_cmd:=arg_cmd; cur_chr:=equiv(cur_cs);
        cur_tok:=t; loc:=link(loc); no_new_control_sequence:=true; goto #;
        end;
      end
    else if (t<tab_token)or(t>=mac_param*max_char_val) then
      begin cur_cs:=0; cur_cmd:=t div max_char_val; cur_chr:=t mod max_char_val;
      if cur_cmd=left_brace then incr(align_state)
      else if cur_cmd=right_brace then decr(align_state);
      cur_tok:=t; loc:=link(loc); no_new_control_sequence:=true; goto #;
      end;
    end;
  get_token;
  #:do_nothing;
  end
@<Declare the procedure called |macro_call|@>=
procedure macro_call; {invokes a user-defined control sequence}
label exit, continue, done, done1, done2, done3, done4, found;
@z

@x [25] BangTex: keep the metadata local until all arguments have matched.
@!match_chr:ASCII_code; {character used in parameter}
begin save_scanner_status:=scanner_status; save_warning_index:=warning_index;
@y
@!match_chr:ASCII_code; {character used in parameter}
@!arg_ends:array[0..8] of two_halves;
@!arg_nodes:halfword; {unlike |m|, count all tokens inside groups}
@!arg_cmd:eight_bits;
@!arg_first:halfword;
begin save_scanner_status:=scanner_status; save_warning_index:=warning_index;
arg_nodes:=0;
@z

@x [25] BangTex: |param_ptr| can decrease during scanning.
  for m:=0 to n-1 do param_stack[param_ptr+m]:=pstack[m];
@y
  for m:=0 to n-1 do
    begin param_stack[param_ptr+m]:=pstack[m];
    param_ends[param_ptr+m]:=arg_ends[m];
    end;
@z

@x [25] BangTex: start a new argument.
  p:=temp_head; m:=0;
@y
  p:=temp_head; m:=0; arg_nodes:=0;
@z

@x [25] BangTex: read arguments and delimiters.
continue: get_token; {set |cur_tok| to the next token of input}
@y
continue: read_arg_token(done3);
@z

@x [25] BangTex: count ordinary argument tokens.
store_new_token(cur_tok);
end
@y
store_new_token(cur_tok); incr(arg_nodes);
end
@z

@x [25] BangTex: count replayed tokens from a partial delimiter match.
    repeat store_new_token(info(t)); incr(m); u:=link(t); v:=s;
@y
    repeat store_new_token(info(t)); incr(arg_nodes); incr(m); u:=link(t); v:=s;
@z

[25] BangTex: copy ordinary token runs inside grouped arguments.
There can be no delimiter match inside a group. Use only existing avail
nodes, so there is no allocation, error handler or input switch within
the run.
@x
loop@+  begin fast_store_new_token(cur_tok); get_token;
@y
loop@+  begin fast_store_new_token(cur_tok); incr(arg_nodes);
  copy_token_run(done4);
  read_arg_token(done2);
@z

@x [25] BangTex: include the closing brace until the outer pair is stripped.
done1: rbrace_ptr:=p; store_new_token(cur_tok);
@y
done1: rbrace_ptr:=p; store_new_token(cur_tok); incr(arg_nodes);
@z

@x [25] BangTex: remember the surviving tail for nonempty arguments.
  begin link(rbrace_ptr):=null; free_avail(p);
  p:=link(temp_head); pstack[n]:=link(p); free_avail(p);
  end
else pstack[n]:=link(temp_head);
@y
  begin link(rbrace_ptr):=null; free_avail(p);
  p:=link(temp_head); pstack[n]:=link(p); free_avail(p);
  arg_ends[n].lh:=rbrace_ptr; arg_ends[n].rh:=arg_nodes-2;
  end
else begin pstack[n]:=link(temp_head);
  arg_ends[n].lh:=p; arg_ends[n].rh:=arg_nodes;
  end;
@z

@x [26.413] BangTex: opt-in preamble audit for clock integer reads.
assign_int: scanned_result(eqtb[m].int)(int_val);
@y
assign_int: begin
  if bangtex_audit_active then
    begin
    if m=int_base+time_code then bangtex_audit_event(1, 0, 0)
    else if m=int_base+day_code then bangtex_audit_event(1, 1, 0)
    else if m=int_base+month_code then bangtex_audit_event(1, 2, 0)
    else if m=int_base+year_code then bangtex_audit_event(1, 3, 0);
    end;
  scanned_result(eqtb[m].int)(int_val);
  end;
@z

@x [26.424] BangTex: opt-in preamble audit for elapsedtime and randomseed.
  elapsed_time_code: cur_val := get_microinterval;
  random_seed_code:  cur_val := random_seed;
@y
  elapsed_time_code: begin
    if bangtex_audit_active then bangtex_audit_event(2, 0, 0);
    cur_val := get_microinterval;
    end;
  random_seed_code: begin
    if bangtex_audit_active then bangtex_audit_event(3, 0, 0);
    cur_val := random_seed;
    end;
@z

[27] BangTex: the_toks splices a complete list into an expanded
definition. Return the count with the tail, including the cases for
strings, a font identifier, a token register and unexpanded text.
@x
p:=temp_head; link(p):=null; k:=b;
@y
p:=temp_head; link(p):=null; k:=b;
list_nodes:=pool_ptr-b;
@z

@x
      incr(k);
      t := @"10000 + (t - @"D800) * @"400 + (so(str_pool[k]) - @"DC00);
@y
      incr(k); decr(list_nodes); {one token for this surrogate pair}
      t := @"10000 + (t - @"D800) * @"400 + (so(str_pool[k]) - @"DC00);
@z

@x
if cur_val_level=ident_val then store_new_token(cs_token_flag+cur_val)
@y
list_nodes:=0;
if cur_val_level=ident_val then
  begin store_new_token(cs_token_flag+cur_val); list_nodes:=1;
  end
@z

@x
    begin fast_store_new_token(info(r)); r:=link(r);
@y
    begin fast_store_new_token(info(r)); r:=link(r); incr(list_nodes);
@z

@x [27.470] BangTex: opt-in preamble audit for creationdate.
pdf_creation_date_code:
  begin
    b := pool_ptr;
    getcreationdate;
@y
pdf_creation_date_code:
  begin
    if bangtex_audit_active then bangtex_audit_event(4, 0, 0);
    b := pool_ptr;
    getcreationdate;
@z

@x [27.470] BangTex: opt-in preamble audit for filemoddate.
    b := pool_ptr;
    getfilemoddate(s);
@y
    if bangtex_audit_active then bangtex_audit_event(5, 0, 0);
    b := pool_ptr;
    getfilemoddate(s);
@z

@x [27.470] BangTex: opt-in preamble audit for uniform/normal deviate.
uniform_deviate_code:     scan_int;
normal_deviate_code:      do_nothing;
@y
uniform_deviate_code: begin
    if bangtex_audit_active then bangtex_audit_event(3, 1, 0);
    scan_int;
    end;
normal_deviate_code: begin
    if bangtex_audit_active then bangtex_audit_event(3, 2, 0);
    do_nothing;
    end;
@z

[27] Count the actual nodes while scanning, including the reference,
parameter text, end_match, and an optional trailing hash_brace.
Keep the running count local across recursive expansion.
@x
@!hash_brace:halfword; {possible `\.{\#\{}' token}
@y
@!hash_brace:halfword; {possible `\.{\#\{}' token}
@!nodes:integer;
@z

@x
p:=def_ref; hash_brace:=0; t:=zero_token;
@y
p:=def_ref; hash_brace:=0; t:=zero_token; nodes:=1;
@z

@x
if hash_brace<>0 then store_new_token(hash_brace);
scan_toks:=p;
@y
if hash_brace<>0 then begin store_new_token(hash_brace); incr(nodes); end;
list_nodes:=nodes;
scan_toks:=p;
@z

@x
  store_new_token(cur_tok);
  end;
done1: store_new_token(end_match_token);
@y
  store_new_token(cur_tok); incr(nodes);
  end;
done1: store_new_token(end_match_token); incr(nodes);
@z

@x
  store_new_token(cur_tok); store_new_token(end_match_token);
@y
  store_new_token(cur_tok); store_new_token(end_match_token); nodes:=nodes+2;
@z

@x
    if macro_def then @<Look for parameter number or \.{\#\#}@>;
  store_new_token(cur_tok);
@y
    if macro_def then @<Look for parameter number or \.{\#\#}@>;
  store_new_token(cur_tok); incr(nodes);
@z

@x
      begin link(p):=link(temp_head); p:=q;
@y
      begin link(p):=link(temp_head); p:=q;
      nodes:=nodes+list_nodes;
@z

@x [29.516] l.9992 - filenames: more_name
begin if (c=" ") and stop_at_space and (not quoted_filename) then
  more_name:=false
else  if c="""" then begin
  quoted_filename:=not quoted_filename;
@y
begin if stop_at_space and (c=" ") and (file_name_quote_char=0) then
  more_name:=false
else if stop_at_space and (file_name_quote_char<>0) and (c=file_name_quote_char) then begin
  file_name_quote_char:=0;
  more_name:=true;
  end
else if stop_at_space and (file_name_quote_char=0) and ((c="""") or (c="'")) then begin
  file_name_quote_char:=c;
  quoted_filename:=true;
@z

@x [29.517] l.10002 - end_name: string recycling
@!j,@!s,@!t: pool_pointer; {running indices}
@!must_quote:boolean; {whether we need to quote a string}
@y
@!j: pool_pointer; {running index}
@z
@x [29.517] l.10002 - end_name: string recycling
str_room(6); {Room for quotes, if needed.}
{add quotes if needed}
if area_delimiter<>0 then begin
  {maybe quote |cur_area|}
  must_quote:=false;
  s:=str_start[str_ptr];
  t:=str_start[str_ptr]+area_delimiter;
  j:=s;
  while (not must_quote) and (j<t) do begin
    must_quote:=str_pool[j]=" "; incr(j);
    end;
  if must_quote then begin
    for j:=pool_ptr-1 downto t do str_pool[j+2]:=str_pool[j];
    str_pool[t+1]:="""";
    for j:=t-1 downto s do str_pool[j+1]:=str_pool[j];
    str_pool[s]:="""";
    if ext_delimiter<>0 then ext_delimiter:=ext_delimiter+2;
    area_delimiter:=area_delimiter+2;
    pool_ptr:=pool_ptr+2;
    end;
  end;
{maybe quote |cur_name|}
s:=str_start[str_ptr]+area_delimiter;
if ext_delimiter=0 then t:=pool_ptr else t:=str_start[str_ptr]+ext_delimiter-1;
must_quote:=false;
j:=s;
while (not must_quote) and (j<t) do begin
  must_quote:=str_pool[j]=" "; incr(j);
  end;
if must_quote then begin
  for j:=pool_ptr-1 downto t do str_pool[j+2]:=str_pool[j];
  str_pool[t+1]:="""";
  for j:=t-1 downto s do str_pool[j+1]:=str_pool[j];
  str_pool[s]:="""";
  if ext_delimiter<>0 then ext_delimiter:=ext_delimiter+2;
  pool_ptr:=pool_ptr+2;
  end;
if ext_delimiter<>0 then begin
  {maybe quote |cur_ext|}
  s:=str_start[str_ptr]+ext_delimiter-1;
  t:=pool_ptr;
  must_quote:=false;
  j:=s;
  while (not must_quote) and (j<t) do begin
    must_quote:=str_pool[j]=" "; incr(j);
    end;
  if must_quote then begin
    str_pool[t+1]:="""";
    for j:=t-1 downto s do str_pool[j+1]:=str_pool[j];
    str_pool[s]:="""";
    pool_ptr:=pool_ptr+2;
    end;
  end;
@y
@z

@x [29.517] l.10011 - end_name: string recycling
    for j:=str_start[str_ptr+1] to pool_ptr-1 do
@y
    for j:=str_start_macro(str_ptr+1) to pool_ptr-1 do
@z

@x [29.517] l.10016 - end_name: string recycling
    for j:=str_start[str_ptr+1] to pool_ptr-1 do
@y
    for j:=str_start_macro(str_ptr+1) to pool_ptr-1 do
@z

@x [29.518] l.10042 - print_file_name: quote if spaces in names.
@d check_quoted(#) == {check if string |#| needs quoting}
if #<>0 then begin
  j:=str_start[#];
  while (not must_quote) and (j<str_start[#+1]) do begin
    must_quote:=str_pool[j]=" "; incr(j);
@y
@d check_quoted(#) == {check if string |#| needs quoting}
if #<>0 then begin
  j:=str_start_macro(#);
  while ((not must_quote) or (quote_char=0)) and (j<str_start_macro(#+1)) do begin
    if str_pool[j]=" " then must_quote:=true
    else if (str_pool[j]="""") or (str_pool[j]="'") then begin
      must_quote:=true;
      quote_char:="""" + "'" - str_pool[j];
    end;
    incr(j);
@z

@x [29.518] l.10042 - print_file_name: quote if spaces in names.
@d print_quoted(#) == {print string |#|, omitting quotes}
if #<>0 then
  for j:=str_start[#] to str_start[#+1]-1 do
    if so(str_pool[j])<>"""" then
      print(so(str_pool[j]))
@y
@d print_quoted(#) == {print string |#|, omitting quotes}
if #<>0 then
  for j:=str_start_macro(#) to str_start_macro(#+1)-1 do begin
    if str_pool[j]=quote_char then begin
      print(quote_char);
      quote_char:="""" + "'" - quote_char;
      print(quote_char);
    end;
    print(str_pool[j]);
  end
@z

@x [29.518] l.10042 - print_file_name: quote if spaces in names.
@!j:pool_pointer; {index into |str_pool|}
begin
must_quote:=false;
check_quoted(a); check_quoted(n); check_quoted(e);
{FIXME: Alternative is to assume that any filename that has to be quoted has
 at least one quoted component...if we pick this, a number of insertions
 of |print_file_name| should go away.
|must_quote|:=((|a|<>0)and(|str_pool|[|str_start|[|a|]]=""""))or
              ((|n|<>0)and(|str_pool|[|str_start|[|n|]]=""""))or
              ((|e|<>0)and(|str_pool|[|str_start|[|e|]]=""""));}
if must_quote then print_char("""");
print_quoted(a); print_quoted(n); print_quoted(e);
if must_quote then print_char("""");
@y
@!quote_char: integer; {current quote char (single or double)}
@!j:pool_pointer; {index into |str_pool|}
begin
must_quote:=false;
quote_char:=0;
check_quoted(a); check_quoted(n); check_quoted(e);
if must_quote then begin
  if quote_char=0 then quote_char:="""";
  print_char(quote_char);
end;
print_quoted(a); print_quoted(n); print_quoted(e);
if quote_char<>0 then print_char(quote_char);
@z

@x [29.519] l.10051 - have append_to_name skip quotes.
@d append_to_name(#)==begin c:=#; if not (c="""") then begin incr(k);
  if k<=file_name_size then name_of_file[k]:=xchr[c];
  end end
@y
@d append_to_name(#)==begin c:=#; incr(k);
  if k<=file_name_size then begin
      if (c < 128) then name_of_file[k]:=c
      else if (c < @"800) then begin
        name_of_file[k]:=@"C0 + c div @"40; incr(k);
        name_of_file[k]:=@"80 + c mod @"40;
      end else begin
		name_of_file[k]:=@"E0 + c div @"1000; incr(k);
		name_of_file[k]:=@"80 + (c mod @"1000) div @"40; incr(k);
		name_of_file[k]:=@"80 + (c mod @"1000) mod @"40;
      end
    end
  end
@z

@x [29.519] l.10047 - pack_file_name, leave room for the extra null
name_of_file:= xmalloc_array (ASCII_code, length(a)+length(n)+length(e)+1);
@y
name_of_file:= xmalloc_array (UTF8_code, (length(a)+length(n)+length(e))*3+1);
@z

@x [29.523] l.10095 - Change to pack_buffered_name as with pack_file_name.
name_of_file := xmalloc_array (ASCII_code, n+(b-a+1)+format_ext_length+1);
for j:=1 to n do append_to_name(xord[ucharcast(TEX_format_default[j])]);
@y
name_of_file := xmalloc_array (UTF8_code, n+(b-a+1)+format_ext_length+1);
for j:=1 to n do append_to_name(TEX_format_default[j]);
@z

@x [29.523] l.10095 - Change to pack_buffered_name as with pack_file_name.
  append_to_name(xord[ucharcast(TEX_format_default[j])]);
@y
  append_to_name(TEX_format_default[j]);
@z

@x [29.525] l.10174 - make_name_string
  k:=1;
  while (k<=name_length)and(more_name(name_of_file[k])) do
@y
  k:=0;
  while (k<name_length16)and(more_name(name_of_file16[k])) do
@z

@x [29.526] l.10194 - stop scanning file name if we're at end-of-line.
  {If |cur_chr| is a space and we're not scanning a token list, check
   whether we're at the end of the buffer. Otherwise we end up adding
   spurious spaces to file names in some cases.}
  if (cur_chr=" ") and (state<>token_list) and (loc>limit) then goto done;
@y
@z

@x [29.536] l.10331
  wlog(' (');
  fputs(translate_filename, log_file);
  wlog(')');
@y
  wlog(' (WARNING: translate-file "');
  fputs(translate_filename, log_file);
  wlog('" ignored)');
@z

@x [29.537] l.10338 - start_input
var temp_str: str_number;
begin scan_file_name; {set |cur_name| to desired file name}
@y
var temp_str: str_number;
@!k:0..file_name_size; {index into |name_of_file16|}
begin scan_file_name; {set |cur_name| to desired file name}
@z

@x [29.537] l.10338 - start_input
     and a_open_in(cur_file, kpse_tex_format) then
    goto done;
@y
     and u_open_in(cur_file, kpse_tex_format, XeTeX_default_input_mode, XeTeX_default_input_encoding) then
    {At this point |name_of_file| contains the actual name found, as a UTF8 string.
     We convert to UTF16, then extract the |cur_area|, |cur_name|, and |cur_ext| from it.}
    begin
    make_utf16_name;
    name_in_progress:=true;
    begin_name;
    stop_at_space:=false;
    k:=0;
    while (k<name_length16)and(more_name(name_of_file16[k])) do
      incr(k);
    stop_at_space:=true;
    end_name;
    name_in_progress:=false;
    goto done;
    end;
@z

@x BangTex: keep native font runtime array allocation and clearing in one place.
@d is_new_mathfont(#)==((font_area[#]=otgr_font_flag) and (isOpenTypeMathFont(font_layout_engine[#])))
@y
@d is_new_mathfont(#)==((font_area[#]=otgr_font_flag) and (isOpenTypeMathFont(font_layout_engine[#])))
@d alloc_native_font_arrays==
  begin font_mapping:=xmalloc_array(void_pointer, font_max);
  font_layout_engine:=xmalloc_array(void_pointer, font_max);
  font_flags:=xmalloc_array(char, font_max);
  font_letter_space:=xmalloc_array(scaled, font_max);
  end
@d clear_native_font(#)==
  begin font_mapping[#]:=0;
  font_layout_engine[#]:=0;
  font_flags[#]:=0;
  font_letter_space[#]:=0;
  end
@z

@x [30.549] l.10682 - texarray
@!font_bc: ^eight_bits;
  {beginning (smallest) character code}
@!font_ec: ^eight_bits;
  {ending (largest) character code}
@y
@!font_bc: ^UTF16_code;
  {beginning (smallest) character code}
@!font_ec: ^UTF16_code;
  {ending (largest) character code}
@z

@x [30.549] l.10682 - texarray
@!font_false_bchar: ^nine_bits;
  {|font_bchar| if it doesn't exist in the font, otherwise |non_char|}
@y
@!font_false_bchar: ^nine_bits;
  {|font_bchar| if it doesn't exist in the font, otherwise |non_char|}
@#
@!font_layout_engine: ^void_pointer; {either an CFDictionaryRef or a XeTeXLayoutEngine}
@!font_mapping: ^void_pointer; { |TECkit_Converter| or 0 }
@!font_flags: ^char; { flags:
  0x01: |font_colored|
  0x02: |font_vertical| }
@!font_letter_space: ^scaled; { letterspacing to be applied to the font }
@!loaded_font_mapping: void_pointer; { used by |load_native_font| to return mapping, if any }
@!loaded_font_flags: char; { used by |load_native_font| to return flags }
@!loaded_font_letter_space: scaled;
@!loaded_font_design_size: scaled;
@!mapped_text: ^UTF16_code; { scratch buffer used while applying font mappings }
@!xdv_buffer: ^char; { scratch buffer used in generating XDV output }
@z

@x [30.561] l.10939 - Check lengths
else print(" not loadable: Metric (TFM) file not found");
@y
else print(" not loadable: Metric (TFM) file or installed font not found");
@z

@x BangTex: distinguish suppressed font probes from normal font requests.
if b_open_in(tfm_file) then begin
@y
if bangtex_open_metric(tfm_file,suppress_fontnotfound_error>0) then begin
@z

@x
@ We need a few subroutines for |new_character|.

@p @t\4@>@<Declare subroutines for |new_character|@>@;
@y
@ The subroutines for |new_character| have been moved.
@z

@x [30.582] l.11276 - MLTeX: call |effective_char| in |new_character|
@p function new_character(@!f:internal_font_number;@!c:eight_bits):pointer;
@y
@p function new_character(@!f:internal_font_number;@!c:ASCII_code):pointer;
@z

@x [30.582] l.11276 - MLTeX: call |effective_char| in |new_character|
begin ec:=effective_char(false,f,qi(c));
@y
begin
if is_native_font(f) then
  begin new_character:=new_native_character(f,c); return;
  end;
ec:=effective_char(false,f,qi(c));
@z

@x [32.619] l.12294 - MLTeX: substitute character in |hlist_out|
label reswitch, move_past, fin_rule, next_p, continue, found;
@y
label reswitch, move_past, fin_rule, next_p, continue, found, check_next, end_node_run;
@z

@x
if list_ptr(p)=null then cur_v:=cur_v+height(p)+depth(p)
@y
if list_ptr(p)=null then begin
    if upwards then cur_v:=cur_v-depth(p)-height(p) else cur_v:=cur_v+height(p)+depth(p);
  end
@z

@x [32.645] l.12780 - use print_file_name
  print_nl("Output written on "); print_file_name(0, output_file_name, 0);
@.Output written on x@>
  print(" ("); print_int(total_pages);
  if total_pages<>1 then print(" pages")
  else print(" page");
  print(", "); print_int(dvi_offset+dvi_ptr); print(" bytes).");
  b_close(dvi_file);
@y
  k:=dvi_close(dvi_file);
  if k=0 then begin
    print_nl("Output written on "); print(output_file_name);
@.Output written on x@>
    print(" ("); print_int(total_pages);
    if total_pages<>1 then print(" pages")
    else print(" page");
    if no_pdf_output then begin
      print(", "); print_int(dvi_offset+dvi_ptr); print(" bytes).");
    end else print(").");
  end else begin
    print_nl("Error "); print_int(k); print(" (");
    if no_pdf_output then print_c_string(strerror(k))
    else print("driver return code");
    print(") generating output;");
    print_nl("file "); print(output_file_name); print(" may not be valid.");
    history:=output_failure;
    end;
@z

@x BangTex: native fonts have no TFM boundary or character tables.
  font_bc[font_ptr]:=0;
  font_ec[font_ptr]:=65535;
@y
  font_bc[font_ptr]:=0;
  font_ec[font_ptr]:=65535;
  {These arrays are also dumped for native fonts and checked on reload.}
  bchar_label[font_ptr]:=non_address;
  font_bchar[font_ptr]:=non_char;
  font_false_bchar[font_ptr]:=non_char;
  char_base[font_ptr]:=0; width_base[font_ptr]:=0;
  italic_base[font_ptr]:=0; lig_kern_base[font_ptr]:=0;
  kern_base[font_ptr]:=0; exten_base[font_ptr]:=0;
@z

@x BangTex: release the temporary space glyphs after font setup.
  free_node(p, native_size(p));
@y
  free_native_glyph_info(p);
  free_node(p, native_size(p));
@z

@x BangTex: discard the character used to look up a math accent.
    s:=get_ot_math_accent_pos(cur_f, g);
@y
    s:=get_ot_math_accent_pos(cur_f, g);
    flush_node_list(q);
@z

@x BangTex: release the replaced accent character.
    free_node(list_ptr(y), native_size(list_ptr(y)));
@y
    free_native_glyph_info(list_ptr(y));
    free_node(list_ptr(y), native_size(list_ptr(y)));
@z

@x BangTex: release the glyph data of a math nucleus.
  free_node(z, native_size(z));
@y
  free_native_glyph_info(z);
  free_node(z, native_size(z));
@z

@x BangTex: discard the temporary math subscript.
    script_g:=get_native_glyph(script_c, 0);
@y
    script_g:=get_native_glyph(script_c, 0);
    flush_node_list(script_c);
@z

@x BangTex: discard the temporary math superscript.
    script_g:=get_native_glyph(script_c, 0);
@y
    script_g:=get_native_glyph(script_c, 0);
    flush_node_list(script_c);
@z

@x BangTex: discard the old layout before reshaping the truncated node.
  native_length(ha):=l;
  set_native_metrics(ha, XeTeX_use_glyph_metrics);
@y
  native_length(ha):=l;
  free_native_glyph_info(ha);
  set_native_metrics(ha, XeTeX_use_glyph_metrics);
@z

@x [43.943] l.18348 - bigtrie: Larger hyphenation tries.
@!trie_used:array[ASCII_code] of trie_opcode;
@y
@!trie_used:array[0..biggest_lang] of trie_opcode;
@z

@x [43.946] l.18416 - bigtrie: And larger tries again.
for k:=0 to 255 do trie_used[k]:=min_trie_op;
@y
for k:=0 to biggest_lang do trie_used[k]:=min_trie_op;
@z

@xx [43.958] l.18638 - bigtrie: Larger tries.
  begin for r:=0 to 256 do clear_trie;
  trie_max:=256;
@y
  begin for r:=0 to max_hyph_char do clear_trie;
  trie_max:=max_hyph_char;
@z

@x BangTex: search for a predecessor only if the tail could merge.
@d check_for_post_char_toks(#)==
@y
@d find_native_predecessor==
  main_ppp:=head;
  if is_native_word_node(main_pp) and (native_font(main_pp)=main_f) then
    while (main_ppp<>main_pp) and (link(main_ppp)<>main_pp) do begin
      if (not is_char_node(main_ppp)) and (type(main_ppp)=disc_node) then begin
        temp_ptr:=main_ppp;
        for main_p:=1 to replace_count(temp_ptr) do main_ppp:=link(main_ppp);
      end;
      if main_ppp<>main_pp then main_ppp:=link(main_ppp);
    end

@d check_for_post_char_toks(#)==
@z

@x BangTex: skip the redundant scan in horizontal mode.
    main_ppp:=head;

    { find node preceding tail, skipping discretionaries }
    while (main_ppp<>main_pp) and (link(main_ppp)<>main_pp) do begin
      if (not is_char_node(main_ppp)) and (type(main_ppp)=disc_node) then begin
        temp_ptr:=main_ppp;
        for main_p:=1 to replace_count(temp_ptr) do main_ppp:=link(main_ppp);
      end;
      if main_ppp<>main_pp then main_ppp:=link(main_ppp);
    end;
@y
    find_native_predecessor;
@z

@x BangTex: skip the redundant scan in restricted horizontal mode.
    main_ppp:=head;

    { find node preceding tail, skipping discretionaries }
    while (main_ppp<>main_pp) and (link(main_ppp)<>main_pp) do begin
      if (not is_char_node(main_ppp)) and (type(main_ppp)=disc_node) then begin
        temp_ptr:=main_ppp;
        for main_p:=1 to replace_count(temp_ptr) do main_ppp:=link(main_ppp);
      end;
      if main_ppp<>main_pp then main_ppp:=link(main_ppp);
    end;
@y
    find_native_predecessor;
@z

@x BangTex: release the glyphs used for contextual space measurement.
            free_node(temp_ptr, native_size(temp_ptr));
@y
            free_native_glyph_info(temp_ptr);
            free_node(temp_ptr, native_size(temp_ptr));
@z

@x [46.1054] BangTex: preserve safe specials across \dump instead of ejecting a page.
function its_all_over:boolean; {do this when \.{\\end} or \.{\\dump} occurs}
label exit;
begin if privileged then
  begin if (page_head=page_tail)and(head=tail)and(dead_cycles=0) then
    begin its_all_over:=true; return;
    end;
  back_input; {we will try to end again after ejecting residual material}
@y
function its_all_over:boolean; {do this when \.{\\end} or \.{\\dump} occurs}
label exit;
var p:pointer;
@!ok:boolean;
begin if privileged then
  begin if (page_head=page_tail)and(head=tail)and(dead_cycles=0) then
    begin its_all_over:=true; return;
    end;
  @<BangTex check specials before dump@>;
  back_input; {we will try to end again after ejecting residual material}
@z

[49] Only immutable macro definitions enter the cache. A protected
definition gains one node at the front without changing its tail.
@x
  q:=scan_toks(true,e);
  if j<>0 then
@y
  q:=scan_toks(true,e);
  if list_nodes>=32 then
    begin def_heads[def_slot(def_ref)]:=def_ref;
    def_ends[def_slot(def_ref)].lh:=q;
    if j<>0 then incr(list_nodes);
    def_ends[def_slot(def_ref)].rh:=list_nodes;
    end;
  if j<>0 then
@z

@x [49.1222] l.22833 - MLTeX: \charsubdef primitive
else begin n:=cur_chr; get_r_token; p:=cur_cs; define(p,relax,256);
@y
else begin n:=cur_chr; get_r_token; p:=cur_cs; define(p,relax,too_big_usv);
@z

@x [49.1275] l.23441 - Same stuff as for \input, this time for \openin.
var c:0..1; {1 for \.{\\openin}, 0 for \.{\\closein}}
@!n:0..15; {stream number}
@y
var c:0..1; {1 for \.{\\openin}, 0 for \.{\\closein}}
@!n:0..15; {stream number}
@!k:0..file_name_size; {index into |name_of_file16|}
@z

@x [49.1275] l.23441 - Same stuff as for \input, this time for \openin.
     and a_open_in(read_file[n], kpse_tex_format) then
    read_open[n]:=just_open;
@y
     and u_open_in(read_file[n], kpse_tex_format, XeTeX_default_input_mode, XeTeX_default_input_encoding) then
    begin
    make_utf16_name;
    name_in_progress:=true;
    begin_name;
    stop_at_space:=false;
    k:=0;
    while (k<name_length16)and(more_name(name_of_file16[k])) do
      incr(k);
    stop_at_space:=true;
    end_name;
    name_in_progress:=false;
    read_open[n]:=just_open;
    if bangtex_audit_active then bangtex_audit_event(6, n, 1);
    end
  else if bangtex_audit_active then
    bangtex_audit_event(6, n, 0);
@z

@x [50.1302] l.23690 - store_fmt_file
@!format_engine: ^text_char;
@y
@!format_engine: ^char;
@z

@x [50.1302] BangTex: audit preamble state and consolidate safe specials at \dump.
begin @<If dumping is not allowed, abort@>;
@y
begin @<If dumping is not allowed, abort@>;
@<BangTex audit preamble state and consolidate specials@>;
@z

@x [50.1303] l.23722 - load_fmt_file
@!format_engine: ^text_char;
@!dummy_xord: ASCII_code;
@!dummy_xchr: text_char;
@!dummy_xprn: ASCII_code;
@y
@!format_engine: ^char;
@z

@x [50.1303] BangTex: preserve dumped contrib_head special_nodes on format reload.
load_fmt_file:=true; return; {it worked!}
@y
@<BangTex restore dumped contrib specials@>;
load_fmt_file:=true; return; {it worked!}
@z

@x [50,1307] l.23779 - texarray
format_engine:=xmalloc_array(text_char,x+4);
@y
format_engine:=xmalloc_array(char,x+4);
@z

@x [50,1307] l.23779 - texarray
@<Dump |xord|, |xchr|, and |xprn|@>;
@y
@z

@x [50.1308] BangTex: release the initial table before loading a format.
libc_free(yhash); libc_free(zeqtb); libc_free(yzmem);
@y
libc_free(yhash); bangtex_eqtb_free(zeqtb); libc_free(yzmem);
@z

@x [50.1308] l.23793 - texarray
format_engine:=xmalloc_array(text_char, x);
@y
format_engine:=xmalloc_array(char, x);
@z

@x [50.1308] l.23793 - texarray
@<Undump |xord|, |xchr|, and |xprn|@>;
@y
@z

@x [50.1308] BangTex: leave unused pages of the sparse hash table untouched.
  yhash:=xmalloc_array(two_halves,1+hash_top-hash_offset);
  hash:=yhash - hash_offset;
  next(hash_base):=0; text(hash_base):=0;
  for x:=hash_base+1 to hash_top do hash[x]:=hash[hash_base];
@y
  {The low and extended hash ranges are separated by the Unicode tables.
   Both fields of an empty entry are zero. |xcalloc_array| adds one to
   each dimension, so a final index of zero gives one |two_halves| per row.}
  yhash:=xcalloc_array(two_halves,1+hash_top-hash_offset,0);
  hash:=yhash - hash_offset;
@z

@x [50.1308] BangTex: reserve independent storage for repeated Unicode ranges.
  zeqtb:=xmalloc_array (memory_word,eqtb_top+1);
@y
  zeqtb:=bangtex_eqtb_new(eqtb_top+2);
@z

@x [50.1309] l.23814 - Make dumping/undumping more efficient.
dump_things(str_start[0], str_ptr+1);
@y
dump_things(str_start_macro(too_big_char), str_ptr+1-too_big_char);
@z

@x [50.1310] l.23829 - Make dumping/undumping more efficient.
undump_checked_things(0, pool_ptr, str_start[0], str_ptr+1);@/
@y
undump_checked_things(0, pool_ptr, str_start_macro(too_big_char), str_ptr+1-too_big_char);@/
@z

@x [50.1317] BangTex: check lengths before adding them to the table index.
if (x<1)or(k+x>eqtb_size+1) then goto bad_fmt;
@y
if (x<1)or(x>eqtb_size+1-k) then goto bad_fmt;
@z

@x [50.1317] BangTex: share complete pages in long runs until first write.
if (x<0)or(k+x>eqtb_size+1) then goto bad_fmt;
for j:=k to k+x-1 do eqtb[j]:=eqtb[k-1];
@y
if (x<0)or(x>eqtb_size+1-k) then goto bad_fmt;
if x<32768 then begin
  for j:=k to k+x-1 do eqtb[j]:=eqtb[k-1];
end else begin
  bangtex_eqtb_repeat(k,x);
  eqtb:=zeqtb; {a failed fixed mapping can move the table back to the heap}
end;
@z

@x [50.1322] l.24000 - Make dumping/undumping more efficient - tfm
  print_file_name(font_name[k],font_area[k],"");
@y
  if is_native_font(k) then
    print_file_name(font_name[k],"","")
  else if font_mapping[k]<>0 then
    begin print_file_name(font_name[k],font_area[k],"");
    print_err("Can't \dump a format with TFM font-mappings");
    help3("You really, really don't want to do this.")
    ("It won't work, and only confuses me.")
    ("(Load them at runtime, not as part of the format file.)");
    error;
    end
  else print_file_name(font_name[k],font_area[k],"");
@z

@x [50.1322] l.24031 - Make dumping/undumping more efficient - tfm
begin {Allocate the font arrays}
@y
begin {Allocate the font arrays}
alloc_native_font_arrays;
@z

@x [50.1322] l.24031 - Make dumping/undumping more efficient - tfm
font_bc:=xmalloc_array(eight_bits, font_max);
font_ec:=xmalloc_array(eight_bits, font_max);
@y
font_bc:=xmalloc_array(UTF16_code, font_max);
font_ec:=xmalloc_array(UTF16_code, font_max);
@z

@x [50.1322] l.24031 - Make dumping/undumping more efficient - tfm
undump_things(font_check[null_font], font_ptr+1-null_font);
@y
for k:=null_font to font_ptr do clear_native_font(k);
undump_things(font_check[null_font], font_ptr+1-null_font);
@z

@x [50.1322] l.24031 - BangTex: reconstruct native font engines after undump.
                     font_false_bchar[null_font], font_ptr+1-null_font);
end
@y
                     font_false_bchar[null_font], font_ptr+1-null_font);
if not bangtex_reload_native_fonts then goto bad_fmt;
end
@z

@x [51.1332] l.24203 - make the main program a procedure, for eqtb hack.
  setup_bound_var (15000)('max_strings')(max_strings);
@y
  setup_bound_var (15000)('max_strings')(max_strings);
  max_strings:=max_strings+too_big_char; {the |max_strings| value doesn't include the 64K synthetic strings}
@z

@x [51.1332] l.24203 - make the main program a procedure, for eqtb hack.
  buffer:=xmalloc_array (ASCII_code, buf_size);
@y
  buffer:=xmalloc_array (UnicodeScalar, buf_size);
@z

@x [51.1332] l.24203 - make the main program a procedure, for eqtb hack.
  input_file:=xmalloc_array (alpha_file, max_in_open);
@y
  input_file:=xmalloc_array (unicode_file, max_in_open);
@z

@x [51.1332] l.24203 (ca.) texarray
  line_stack:=xmalloc_array (integer, max_in_open);
@y
  line_stack:=xmalloc_array (integer, max_in_open);
  eof_seen:=xmalloc_array (boolean, max_in_open);
  grp_stack:=xmalloc_array (save_pointer, max_in_open);
  if_stack:=xmalloc_array (pointer, max_in_open);
@z

@x [51.1332] BangTex: the parameter metadata lives only on the input stack.
  param_stack:=xmalloc_array (halfword, param_size);
@y
  param_stack:=xmalloc_array (halfword, param_size);
  param_ends:=xmalloc_array (two_halves, param_size);
@z

@x [51.1332] BangTex: initialize the same sparse table in INITEX.
  yhash:=xmalloc_array (two_halves,1+hash_top-hash_offset);
  hash:=yhash - hash_offset;   {Some compilers require |hash_offset=0|}
  next(hash_base):=0; text(hash_base):=0;
  for hash_used:=hash_base+1 to hash_top do hash[hash_used]:=hash[hash_base];
@y
  yhash:=xcalloc_array(two_halves,1+hash_top-hash_offset,0);
  hash:=yhash - hash_offset;
@z

@x [51.1333] l.24254 - Print new line before termination; switch to editor if necessary.
    print_file_name(0, log_name, 0); print_char(".");
@y
    print(log_name); print_char(".");
@z

@x [51.1337] BangTex: keep primary format diagnostic and support Zygote parking.
if (format_ident=0)or(buffer[loc]="&")or dump_line then
  begin if format_ident<>0 then initialize; {erase preloaded format}
  if not open_fmt_file then goto final_end;
  if not load_fmt_file then
    begin w_close(fmt_file); goto final_end;
    end;
  w_close(fmt_file);
  eqtb:=zeqtb;
  while (loc<limit)and(buffer[loc]=" ") do incr(loc);
  end;
@y
begin
if (not bangtex_zygote_child) and ((format_ident=0)or(buffer[loc]="&")or dump_line) then
  begin if format_ident<>0 then initialize; {erase preloaded format}
  if not open_fmt_file then goto final_end;
  if not load_fmt_file then
    begin w_discard(fmt_file); goto final_end;
    end;
  w_close(fmt_file);
  eqtb:=zeqtb;
  if bangtex_zygote_warmup then
    begin if not bangtex_zygote_park(interaction) then goto final_end;
    goto start_of_TEX;
    end;
  while (loc<limit)and(buffer[loc]=" ") do incr(loc);
  end
else if bangtex_zygote_child then
  while (loc<limit)and(buffer[loc]=" ") do incr(loc);
end;
@z

@x [51.1337] l.24371 (ca.) texarray
  trie_root:=0; trie_c[0]:=si(0); trie_ptr:=0;
@y
  trie_root:=0; trie_c[0]:=si(0); trie_ptr:=0;
  hyph_root:=0; hyph_start:=0;
@z

@x [51.1337] l.24371 - Allocate hyphenation tries, do char translation, MLTeX
  {Allocate and initialize font arrays}
@y
  {Allocate and initialize font arrays}
  alloc_native_font_arrays;
@z

@x [51.1337] l.24371 - Allocate hyphenation tries, do char translation, MLTeX
  font_bc:=xmalloc_array(eight_bits, font_max);
  font_ec:=xmalloc_array(eight_bits, font_max);
@y
  font_bc:=xmalloc_array(UTF16_code, font_max);
  font_ec:=xmalloc_array(UTF16_code, font_max);
@z

@x [51.1337] l.24371 - Allocate hyphenation tries, do char translation, MLTeX
  param_base[null_font]:=-1;
@y
  clear_native_font(null_font);
  param_base[null_font]:=-1;
@z

@x [53.1348] (do_extension) Remove unused variables
var k:integer; {all-purpose integers}
@y
var i,@!j,@!k:integer; {all-purpose integers}
@z

@x [53.1354] BangTex: preamble audit and dump/undump specials modules.
@<Implement \.{\\setrandomseed}@>=
begin
  scan_int;
  if cur_val<0 then negate(cur_val);
  random_seed := cur_val;
  init_randoms(random_seed);
end

@ @<Implement \.{\\resettimer}@>=
begin
  seconds_and_micros(epochseconds,microseconds);
end
@y
@<Implement \.{\\setrandomseed}@>=
begin
  if bangtex_audit_active then bangtex_audit_event(3, 3, 0);
  scan_int;
  if cur_val<0 then negate(cur_val);
  random_seed := cur_val;
  init_randoms(random_seed);
end

@ @<Implement \.{\\resettimer}@>=
begin
  if bangtex_audit_active then bangtex_audit_event(2, 1, 0);
  seconds_and_micros(epochseconds,microseconds);
end

@ @<BangTex audit preamble state and consolidate specials@>=
if bangtex_audit_active then
  begin
  if (nest_ptr<>0)or(mode<>vmode) then
    bangtex_audit_event(10, nest_ptr, mode);
  if page_contents<>empty then
    bangtex_audit_event(11, page_contents, 0);
  for j:=0 to 15 do
    if write_open[j] then bangtex_audit_event(12, j, 0);
  for j:=0 to 15 do
    if read_open[j]<>closed then bangtex_audit_event(15, j, 0);
  k:=1; q:=null;
  p:=link(page_head);
  while p<>null do
    begin
    if is_char_node(p) then
      begin k:=0; bangtex_audit_event(13, -1, 0);
      end
    else if (type(p)=whatsit_node)and(subtype(p)=special_node) then
      begin
      l:=selector; j:=pool_ptr; selector:=new_string;
      show_token_list(link(write_tokens(p)), null, pool_size-pool_ptr);
      bangtex_audit_special(j, pool_ptr);
      pool_ptr:=j; selector:=l;
      end
    else if (type(p)=whatsit_node)and(subtype(p)=write_node)and
            (write_stream(p)<=17) then
      begin
      if link(write_tokens(p))<>null then
        bangtex_audit_event(16, write_stream(p), 0);
      end
    else begin k:=0; bangtex_audit_event(13, type(p), subtype(p));
      end;
    q:=p; p:=link(p);
    end;
  p:=link(contrib_head);
  while p<>null do
    begin
    if is_char_node(p) then
      begin k:=0; bangtex_audit_event(14, -1, 0);
      end
    else if (type(p)=whatsit_node)and(subtype(p)=special_node) then
      begin
      l:=selector; j:=pool_ptr; selector:=new_string;
      show_token_list(link(write_tokens(p)), null, pool_size-pool_ptr);
      bangtex_audit_special(j, pool_ptr);
      pool_ptr:=j; selector:=l;
      end
    else if (type(p)=whatsit_node)and(subtype(p)=write_node)and
            (write_stream(p)<=17) then
      begin
      if link(write_tokens(p))<>null then
        bangtex_audit_event(16, write_stream(p), 0);
      end
    else begin k:=0; bangtex_audit_event(14, type(p), subtype(p));
      end;
    p:=link(p);
    end;
  if (k=1)and(link(page_head)<>null) then
    begin
    link(q):=link(contrib_head);
    link(contrib_head):=link(page_head);
    link(page_head):=null;
    page_tail:=page_head;
    end;
  end

@ @<BangTex restore dumped contrib specials@>=
if link(contrib_head)<>null then
  begin p:=link(contrib_head); q:=contrib_head; j:=1;
  while (p<>null)and(j=1) do
    begin
    if is_char_node(p) then j:=0
    else if (type(p)=whatsit_node)and
            ((subtype(p)=special_node)or
             ((subtype(p)=write_node)and(write_stream(p)<=17))) then
      begin q:=p; p:=link(p);
      end
    else j:=0;
    end;
  if j=1 then tail:=q;
  end

@ @<BangTex check specials before dump@>=
if bangtex_audit_active and (cur_chr=1) then
  begin
  ok:=(page_contents=empty)and(dead_cycles<max_dead_cycles);
  if not ok then
    bangtex_audit_event(11, page_contents, dead_cycles);
  p:=link(page_head);
  while p<>null do
    begin
    if is_char_node(p) then
      begin ok:=false; bangtex_audit_event(13, -1, 0);
      end
    else if (type(p)=whatsit_node)and
            ((subtype(p)=special_node)or
             ((subtype(p)=write_node)and(write_stream(p)<=17))) then
      do_nothing
    else begin ok:=false; bangtex_audit_event(13, type(p), subtype(p));
      end;
    p:=link(p);
    end;
  p:=link(contrib_head);
  while p<>null do
    begin
    if is_char_node(p) then
      begin ok:=false; bangtex_audit_event(14, -1, 0);
      end
    else if (type(p)=whatsit_node)and
            ((subtype(p)=special_node)or
             ((subtype(p)=write_node)and(write_stream(p)<=17))) then
      do_nothing
    else begin ok:=false; bangtex_audit_event(14, type(p), subtype(p));
      end;
    p:=link(p);
    end;
  if ok then
    begin its_all_over:=true; return;
    end;
  end
@z

@x [53.1370] BangTex: opt-in preamble audit for file and shell writes.
if j=18 then selector := new_string
else if write_open[j] then selector:=j
@y
if j=18 then
  begin if bangtex_audit_active then bangtex_audit_event(8, 18, 0);
  selector := new_string;
  end
else if write_open[j] then
  begin if bangtex_audit_active then bangtex_audit_event(8, j, 0);
  selector:=j;
  end
@z

@x [53.1370] l.24779 - system: (write_out) \write18{foo} => system(foo).
    print(so(str_pool[str_start[str_ptr]+d])); {N.B.: not |print_char|}
@y
    print(so(str_pool[str_start_macro(str_ptr)+d])); {N.B.: not |print_char|}
@z

@x [53.1370] l.24779 - system: (write_out) \write18{foo} => system(foo).
        str_pool[str_start[str_ptr]+d]:=xchr[str_pool[str_start[str_ptr]+d]];
        if (str_pool[str_start[str_ptr]+d]=null_code)
@y
      if (str_pool[str_start_macro(str_ptr)+d]=null_code)
@z

@x [53.1370] l.24779 - convert from UTF-16 to UTF-8 for system(3).
      runsystem_ret := runsystem(conststringcast(addressof(
                                              str_pool[str_start[str_ptr]])));
@y
      if name_of_file then libc_free(name_of_file);
      name_of_file := xmalloc(cur_length * 3 + 2);
      k := 0;
      for d:=0 to cur_length-1 do
        append_to_name(str_pool[str_start_macro(str_ptr)+d]);
      name_of_file[k+1] := 0;
      runsystem_ret := runsystem(conststringcast(name_of_file+1));
@z

@x [53.1370] l.24779 - system: (write_out) \write18{foo} => system(foo).
  pool_ptr:=str_start[str_ptr];  {erase the string}
@y
  pool_ptr:=str_start_macro(str_ptr);  {erase the string}
@z

@x [53.1374] BangTex: opt-in preamble audit for \openout.
      write_open[j]:=true;
@y
      write_open[j]:=true;
      if bangtex_audit_active then bangtex_audit_event(7, j, 0);
@z

@x [53a.1379] l.??? -etex command line switch
@!init if (buffer[loc]="*")and(format_ident=" (INITEX)") then
@y
@!init if (etex_p or(buffer[loc]="*"))and(format_ident=" (INITEX)") then
@z

@x [53a.1379] l.??? -etex command line switch
  incr(loc); eTeX_mode:=1; {enter extended mode}
@y
  if buffer[loc]="*" then incr(loc);
  eTeX_mode:=1; {enter extended mode}
@z

@x [53a.1383] l.??? -etex command line switch
@!eTeX_mode: 0..1; {identifies compatibility and extended mode}
@y
@!eTeX_mode: 0..1; {identifies compatibility and extended mode}
@!etex_p: boolean; {was the -etex option specified}
@z

@x [53a.1391] l.??? texarray
@!eof_seen : array[1..max_in_open] of boolean; {has eof been seen?}
@y
@!eof_seen : ^boolean; {has eof been seen?}
@z

[53a] BangTex: scan balanced text for unexpanded, detokenize and
scantokens. The temporary reference count is not in the returned list.
@x
procedure scan_general_text;
label found;
@y
procedure scan_general_text;
label found, done, done1;
@z

@x
begin s:=scanner_status; w:=warning_index; d:=def_ref;
@y
@!t:halfword;
@!arg_cmd:eight_bits;
@!arg_first,@!arg_nodes:halfword;
begin s:=scanner_status; w:=warning_index; d:=def_ref; arg_nodes:=0;
@z

@x
loop@+  begin get_token;
  if cur_tok<right_brace_limit then
    if cur_cmd<right_brace then incr(unbalance)
@y
loop@+  begin copy_token_run(done1); read_arg_token(done);
  if cur_tok<right_brace_limit then
    if cur_cmd<right_brace then incr(unbalance)
@z

@x
  store_new_token(cur_tok);
  end;
found: q:=link(def_ref); free_avail(def_ref); {discard reference count}
@y
  store_new_token(cur_tok); incr(arg_nodes);
  end;
found: list_nodes:=arg_nodes;
q:=link(def_ref); free_avail(def_ref); {discard reference count}
@z

@x [53a.1506] l.??? texarray
@!grp_stack : array[0..max_in_open] of save_pointer; {initial |cur_boundary|}
@!if_stack : array[0..max_in_open] of pointer; {initial |cond_ptr|}
@y
@!grp_stack : ^save_pointer; {initial |cur_boundary|}
@!if_stack : ^pointer; {initial |cond_ptr|}
@z

@x [54.1376] l.24903 - print_csnames
      for c := str_start[text(h)] to str_start[text(h) + 1] - 1
@y
      for c := str_start_macro(text(h)) to str_start_macro(text(h) + 1) - 1
@z

@x [54.1376] l.24903 - Dumping/Undumping
@ Dumping the |xord|, |xchr|, and |xprn| arrays.  We dump these always
in the format, so a TCX file loaded during format creation can set a
default for users of the format.

@<Dump |xord|, |xchr|, and |xprn|@>=
dump_things(xord[0], 256);
dump_things(xchr[0], 256);
dump_things(xprn[0], 256);

@ Undumping the |xord|, |xchr|, and |xprn| arrays.  This code is more
complicated, because we want to ensure that a TCX file specified on
the command line will override whatever is in the format.  Since the
tcx file has already been loaded, that implies throwing away the data
in the format.  Also, if no |translate_filename| is given, but
|eight_bit_p| is set we have to make all characters printable.

@<Undump |xord|, |xchr|, and |xprn|@>=
if translate_filename then begin
  for k:=0 to 255 do undump_things(dummy_xord, 1);
  for k:=0 to 255 do undump_things(dummy_xchr, 1);
  for k:=0 to 255 do undump_things(dummy_xprn, 1);
  end
else begin
  undump_things(xord[0], 256);
  undump_things(xchr[0], 256);
  undump_things(xprn[0], 256);
  if eight_bit_p then
    for k:=0 to 255 do
      xprn[k]:=1;
end;


@y
@z

@x
  while s>255 do  {first 256 strings depend on implementation!!}
@y
  while s>65535 do  {first 64K strings don't really exist in the pool!}
@z

@x
@!mltex_enabled_p:boolean;  {enable character substitution}
@y
@!mltex_enabled_p:boolean;  {enable character substitution}
@!native_font_type_flag:integer; {used by XeTeX font loading code to record which font technology was used}
@!xtx_ligature_present:boolean; {to suppress tfm font mapping of char codes from ligature nodes (already mapped)}
@z

@x [54/web2c.???] l.??? needed earlier
replacement, but always existing character |font_bc[f]|.
@^inner loop@>

@<Declare additional functions for ML\TeX@>=
function effective_char(@!err_p:boolean;
@y
replacement, but always existing character |font_bc[f]|.
@^inner loop@>

@<Declare \eTeX\ procedures for sc...@>=
function effective_char(@!err_p:boolean;
@z

@x
begin result:=c;  {return |c| unless it does not exist in the font}
@y
begin if (not xtx_ligature_present) and (font_mapping[f]<>nil) then
  c:=apply_tfm_font_mapping(font_mapping[f],c);
xtx_ligature_present:=false;
result:=c;  {return |c| unless it does not exist in the font}
@z

@x
begin if not mltex_enabled_p then
@y
begin if (not xtx_ligature_present) and (font_mapping[f]<>nil) then
  c:=apply_tfm_font_mapping(font_mapping[f],c);
xtx_ligature_present:=false;
if not mltex_enabled_p then
@z

@x
effective_char_info:=null_character;
exit:end;
@y
effective_char_info:=null_character;
exit:end;
@#
@<Declare subroutines for |new_character|@>@;
@z
