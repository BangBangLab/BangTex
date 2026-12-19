@x
ll:=l; for d:=0 to l-1 do if buffer[j+d]>=@"10000 then incr(ll);
@y
@z
@x
@<Compute the hash code |h|@>=
h:=0;
for k:=j to j+l-1 do
  begin h:=h+h+buffer[k];
  while h>=hash_prime do h:=h-hash_prime;
  end
@y
@<Compute the hash code |h|@>=
ll:=l; h:=0;
for k:=j to j+l-1 do
  begin h:=h+h+buffer[k];
  if buffer[k]>=@"10000 then incr(ll);
  if h>=@"10000000 then h:=h mod hash_prime;
  end;
h:=h mod hash_prime
@z
